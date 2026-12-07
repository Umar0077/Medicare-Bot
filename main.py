"""Main FastAPI application for Lisa — Medicare AI Voice Bot Prototype."""

from __future__ import annotations

import asyncio
import anyio
from collections import deque
from contextlib import asynccontextmanager
import copy
import json
import logging
import os
import re
import time
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from voicebot.config import (
    CampaignConfig,
    CampaignStore,
    STTConfig,
    ScreeningCriteriaConfig,
    build_default_config_from_env,
)
from voicebot.llm import OpenRouterLLMProvider
from voicebot.models import ConversationState, CustomerIntent, FinalOutcome, SessionContext, TurnPhase
from voicebot.nlu import detect_global_intent
from voicebot.monitoring import MetricsCollector
from voicebot.state_machine import ConversationEngine
from voicebot.stt import (
    STTResult,
    VoskModelManager,
    VoskSTTSession,
    _BaseDeepgramClient,
    compute_rms,
    create_deepgram_client,
    validate_pcm16_chunk,
)
from voicebot.tts import TTSManager, format_for_tts, sanitize_for_tts, split_tts_sentences
from voicebot.turn_completion import (
    assess_utterance_completeness,
    is_immediate_stop_or_optout,
    merge_transcript_segments,
)
from voicebot.web_ui import TEST_PAGE_HTML
from voicebot.browser_transport import BrowserTransport
from voicebot.session import ConversationSession, SessionServices
from voicebot.timing import PipelineTrace, elapsed_ms
from voicebot.smart_mic import SmartMicrophone, MicSettings, profile_settings, pipeline_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("voicebot")

# ── Core Application Singletons ──────────────────────────────────────────────
default_campaign, voice_profiles = build_default_config_from_env()
demo_enabled = os.getenv('LISA_INTERNAL_DEMO') == 'helena'
if demo_enabled:
    from voicebot.demo_tts import demo_configuration, HelenaTTSManager
    default_campaign, voice_profiles = demo_configuration(
        default_campaign, os.getenv('DEEPGRAM_TTS_API_KEY') or default_campaign.stt.deepgram_api_key,
        fallback=os.getenv('DEMO_EDGE_FALLBACK', 'yes') == 'yes')
campaign_store = CampaignStore(default_campaign)
metrics = MetricsCollector()
vosk_manager = VoskModelManager()
llm_provider = OpenRouterLLMProvider(default_campaign.llm)
tts_manager = (HelenaTTSManager if demo_enabled else TTSManager)(default_campaign.tts, voice_profiles)
engine = ConversationEngine(llm_provider=llm_provider)

def _generic_prewarm_phrases(campaign: CampaignConfig) -> list[str]:
    """Approved generic non-individualized phrases to pre-warm into TTS cache."""
    if campaign.natural_demo:
        # Demand-fill the generic cache; legacy warmups compete with live demo speech.
        return []
    return [
        campaign.format_greeting(),
        "Glad to hear that! Is it okay if I ask you a couple of quick Medicare-related questions?",
        "Glad to hear that—I'm doing well, thank you! Is it okay if I ask you a couple of quick Medicare-related questions?",
        "I'm sorry to hear that. Would you prefer to leave this for another time?",
        f"Thank you. {campaign.medicare_question}",
        f"Great, thank you. {campaign.medicare_question}",
        campaign.medicare_question,
        campaign.age_question,
        "Got it. May I ask how old you are?",
        "Thanks for confirming. May I ask how old you are?",
        "Okay, thank you. May I ask how old you are?",
        "All right. May I ask how old you are?",
        campaign.transfer_consent_question,
        "Did you mean Medicare Part A?",
        "Sorry, did you say Medicare Part B?",
        "Just to confirm, did you mean both Part A and Part B?",
        "Does your card say Hospital Part A, Medical Part B, or both?",
        "No problem. Do you have the red, white and blue Medicare card, or would you prefer to leave it unconfirmed?",
        "Part A generally relates to hospital coverage, while Part B relates to medical coverage. Do you know which one you have, or do you have the red, white and blue Medicare card?",
        "Thank you. I'll mark you ready to connect with a licensed insurance agent now.",
        "I completely understand. Thank you for your time today, and have a wonderful day.",
        "Of course, thank you for your time. Have a great day.",
    ]


@asynccontextmanager
async def _app_lifespan(_app: FastAPI):
    # Kick off non-blocking startup TTS cache pre-warm for the configured default voice/rate
    prewarm_task = asyncio.create_task(
        tts_manager.prewarm_phrases(
            _generic_prewarm_phrases(campaign_store.get()),
            profile_id="default_synthetic",
            rate=default_campaign.tts.speaking_rate,
        )
    )
    try:
        yield
    finally:
        if not prewarm_task.done():
            prewarm_task.cancel()
            await asyncio.gather(prewarm_task, return_exceptions=True)
        await tts_manager.close()


app = FastAPI(title="Lisa — Medicare AI Voice Bot Prototype", lifespan=_app_lifespan)


# ── Request/Response Models ──────────────────────────────────────────────────

class CampaignUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    company_name: Optional[str] = Field(default=None, max_length=120)
    bot_name: Optional[str] = Field(default=None, max_length=64)
    greeting_template: Optional[str] = Field(default=None, max_length=500)
    medicare_question: Optional[str] = Field(default=None, max_length=300)
    age_question: Optional[str] = Field(default=None, max_length=300)
    max_clarification_retries: Optional[int] = Field(default=None, ge=0, le=5)
    silence_timeout_ms: Optional[int] = Field(default=None, ge=150, le=3000)
    screening_enabled: Optional[bool] = None
    min_age: Optional[int] = Field(default=None, ge=18, le=100)
    max_age: Optional[int] = Field(default=None, ge=18, le=110)
    allow_under_65_disability: Optional[bool] = None
    allow_low_income_pathway: Optional[bool] = None


class VoicePreviewRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    profile_id: str = "default_synthetic"
    rate: str = "+0%"


def _verify_admin_access(
    x_admin_token: Optional[str],
    authorization: Optional[str],
) -> None:
    expected = os.getenv("CAMPAIGN_ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=403,
            detail="Campaign modification is locked (CAMPAIGN_ADMIN_TOKEN not configured).",
        )
    provided = x_admin_token or ""
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid admin credentials.")


# ── HTTP Endpoints ───────────────────────────────────────────────────────────

@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "lisa-medicare-voicebot"}


@app.get("/ready")
async def readiness_check() -> dict[str, Any]:
    cfg = campaign_store.get()
    return {
        "ready": True,
        "bot_name": cfg.bot_name,
        "company_name": cfg.company_name,
        "stt_requested_provider": cfg.stt.provider,
        "stt_requested_model": cfg.stt.model,
        "deepgram_key_configured": bool(cfg.stt.deepgram_api_key),
        "stt_utterance_end_ms": cfg.stt.utterance_end_ms,
        "stt_model_loaded": vosk_manager.model is not None,
        "stt_model_name": vosk_manager.model_name or "unavailable",
        "stt_model_path": vosk_manager.model_path or "unavailable",
        "llm_configured": llm_provider.is_configured,
        "tts_profiles": len(tts_manager.list_profiles()),
    }


@app.get("/metrics")
async def get_metrics() -> dict[str, Any]:
    return metrics.snapshot()


@app.get("/campaign")
async def get_campaigns() -> dict[str, Any]:
    return campaign_store.list_public()


@app.post("/campaign")
async def upsert_campaign(
    req: CampaignUpdateRequest,
    x_admin_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    _verify_admin_access(x_admin_token, authorization)
    base = campaign_store.get()
    if req.min_age is not None and req.max_age is not None and req.min_age > req.max_age:
        raise HTTPException(status_code=422, detail="min_age cannot exceed max_age.")

    screening = ScreeningCriteriaConfig(
        enabled=req.screening_enabled if req.screening_enabled is not None else base.screening.enabled,
        compliance_approved=base.screening.compliance_approved,
        min_age=req.min_age if req.min_age is not None else base.screening.min_age,
        max_age=req.max_age if req.max_age is not None else base.screening.max_age,
        allow_under_65_disability=(
            req.allow_under_65_disability
            if req.allow_under_65_disability is not None
            else base.screening.allow_under_65_disability
        ),
        allow_low_income_pathway=(
            req.allow_low_income_pathway
            if req.allow_low_income_pathway is not None
            else base.screening.allow_low_income_pathway
        ),
    )

    updated = CampaignConfig(
        name=req.name,
        natural_demo=base.natural_demo,
        company_name=req.company_name or base.company_name,
        bot_name=req.bot_name or base.bot_name,
        greeting_template=base.greeting_template if base.natural_demo else (req.greeting_template or base.greeting_template),
        medicare_question=req.medicare_question or base.medicare_question,
        age_question=req.age_question or base.age_question,
        transfer_consent_question=base.transfer_consent_question,
        max_clarification_retries=(
            req.max_clarification_retries
            if req.max_clarification_retries is not None
            else base.max_clarification_retries
        ),
        max_silence_prompts=base.max_silence_prompts,
        silence_timeout_ms=req.silence_timeout_ms or base.silence_timeout_ms,
        screening=screening,
        llm=base.llm,
        tts=base.tts,
        stt=base.stt,
    )
    campaign_store.upsert(updated, set_active=True)
    return {"status": "success", "campaign": req.name}


@app.get("/voices")
async def list_voices() -> dict[str, Any]:
    return {"profiles": tts_manager.list_profiles()}


@app.post("/voices/preview")
async def preview_voice(req: VoicePreviewRequest) -> Response:
    result = await tts_manager.synthesize(
        req.text,
        profile_id=req.profile_id,
        rate=req.rate,
    )
    headers = {
        "X-TTS-Provider": result.provider_used,
        "X-Generation-Latency-Ms": str(round(result.generation_latency_ms, 1)),
        "X-First-Audio-Latency-Ms": str(round(result.first_audio_latency_ms, 1)),
        "X-TTS-Fallback": str(result.fallback_used).lower(),
    }
    if result.error:
        headers["X-TTS-Warning"] = result.error[:180]
    return Response(content=result.audio_bytes, media_type=result.content_type, headers=headers)


@app.get("/test")
async def get_test_page() -> HTMLResponse:
    page = TEST_PAGE_HTML
    if demo_enabled:
        page = page.replace('</head>', '<script>window.lisaHelenaDemo=true;</script></head>')
        page = page.replace('Hi, this is Lisa, an automated assistant from Low Insurance Cost Medicare. How are you doing today?',
                            'Hi, this is Lisa, your AI assistant with Low Insurance Cost Medicare. How are you today?')
    return HTMLResponse(page)


# ── Background Cache Pre-warmer ──────────────────────────────────────────────

async def _precache_static_phrases(
    campaign: CampaignConfig,
    profile_id: str = "default_synthetic",
    rate: Optional[str] = None,
) -> None:
    eff_rate = rate or campaign.tts.speaking_rate
    if tts_manager.is_profile_warmed(profile_id, eff_rate):
        return
    await tts_manager.prewarm_phrases(
        _generic_prewarm_phrases(campaign),
        profile_id=profile_id,
        rate=eff_rate,
    )


# ── Browser composition root: preserve the public WebSocket endpoint ──────────

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str) -> None:
    services = SessionServices(
        get_campaign=lambda: campaign_store.get(),
        engine=engine,
        tts_manager=tts_manager,
        metrics=metrics,
        vosk_manager=vosk_manager,
        create_stt=lambda *args, **kwargs: create_deepgram_client(*args, **kwargs),
        create_microphone=lambda *args, **kwargs: SmartMicrophone(*args, **kwargs),
        prewarm=lambda *args, **kwargs: _precache_static_phrases(*args, **kwargs),
    )
    await ConversationSession(services).run(BrowserTransport(websocket), client_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=False)
