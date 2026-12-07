"""Configuration management, environment loading, and atomic campaign store."""

from __future__ import annotations

import copy
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


def load_dotenv_file(env_path: str = ".env") -> None:
    """Lightweight .env loader with UTF-8 BOM and whitespace handling."""
    path = Path(env_path)
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip().lstrip("\ufeff")
            val = val.strip().strip('"').strip("'").strip()
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception:
        pass


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class ScreeningCriteriaConfig:
    """Configurable internal campaign screening rules.

    Note: `enabled` defaults to False for real-world deployment until reviewed
    and approved by the compliance team. `prototype_testing_enabled` allows
    authorized browser-demo testing when explicitly enabled.
    """

    enabled: bool = False
    compliance_approved: bool = False
    min_age: int = 65
    max_age: int = 85
    allow_under_65_disability: bool = True
    allow_low_income_pathway: bool = False


@dataclass(frozen=True)
class LLMConfig:
    """OpenRouter / LLM provider configuration."""

    api_key: str = ""
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "meta-llama/llama-3.1-8b-instruct"
    temperature: float = 0.2
    max_tokens: int = 160
    timeout_seconds: float = 8.0
    retry_limit: int = 1


@dataclass(frozen=True)
class VoiceProfile:
    """A single voice profile configuration (default synthetic or custom)."""

    profile_id: str
    label: str
    provider: str
    voice_id: str
    language: str = "en-US"
    model: str = ""
    authorized: bool = False
    is_custom: bool = False
    notes: str = ""


@dataclass(frozen=True)
class TTSConfig:
    """Modular TTS configuration."""

    provider: str = "edge_tts"
    api_key: str = ""
    voice_id: str = "en-US-EmmaNeural"
    model: str = ""
    language: str = "en-US"
    speaking_rate: str = "+20%"
    pitch: str = "+0Hz"
    volume: str = "+0%"
    streaming_enabled: bool = True
    timeout_seconds: float = 10.0
    retry_limit: int = 1
    fallback_provider: str = "edge_tts"
    fallback_voice: str = "en-US-EmmaNeural"
    custom_voice_authorized: bool = False


@dataclass(frozen=True)
class STTConfig:
    """Speech recognition, Deepgram streaming, and VAD configuration."""

    provider: str = "deepgram"
    model: str = "nova-3"
    deepgram_api_key: str = ""
    device: str = "cpu"
    compute_type: str = "int8"
    language: str = "en-US"
    beam_size: int = 1
    timeout_seconds: float = 10.0
    fallback_provider: str = "vosk"
    strict_deepgram: bool = False
    sample_rate: int = 16000
    silence_timeout_ms: int = 380
    quick_word_timeout_ms: int = 240
    endpointing_ms: int = 650
    utterance_end_ms: int = 1200
    pre_roll_ms: int = 300
    post_roll_ms: int = 200
    vad_rms_threshold: float = 200.0
    barge_in_rms_threshold: float = 380.0
    barge_in_min_chars: int = 3
    min_confidence: float = 0.45
    max_audio_queue_chunks: int = 100
    session_timeout_seconds: int = 600


@dataclass(frozen=True)
class CampaignConfig:
    """Immutable snapshot of a campaign's configuration."""

    name: str = "default"
    company_name: str = "Low Insurance Cost Medicare"
    bot_name: str = "Lisa"
    greeting_template: str = (
        "Hi, this is {bot_name}, an automated assistant from {company_name}. "
        "How are you doing today?"
    )
    medicare_question: str = "Do you currently have Medicare Part A or Part B?"
    age_question: str = "Okay, thank you. May I ask how old you are?"
    transfer_consent_question: str = (
        "Thank you for answering those questions. Would you like to speak with "
        "a licensed insurance agent who can explain your options?"
    )
    max_clarification_retries: int = 2
    max_silence_prompts: int = 2
    silence_timeout_ms: int = 450
    screening: ScreeningCriteriaConfig = field(default_factory=ScreeningCriteriaConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    natural_demo: bool = False
    internal_telephone_demo: bool = False  # Opt-in fictional lab only; never loaded from server environment.

    def format_greeting(self) -> str:
        return self.greeting_template.format(
            bot_name=self.bot_name,
            company_name=self.company_name,
        )


def build_default_config_from_env() -> tuple[CampaignConfig, dict[str, VoiceProfile]]:
    """Build initial campaign config and voice profiles from environment."""
    load_dotenv_file()

    company_name = os.getenv("COMPANY_NAME", "").strip() or "Low Insurance Cost Medicare"
    bot_name = os.getenv("BOT_NAME", "Lisa").strip() or "Lisa"

    screening = ScreeningCriteriaConfig(
        enabled=_env_bool("SCREENING_ENABLED", False),
        compliance_approved=_env_bool("SCREENING_COMPLIANCE_APPROVED", False),
        min_age=_env_int("SCREENING_MIN_AGE", 65),
        max_age=_env_int("SCREENING_MAX_AGE", 85),
        allow_under_65_disability=_env_bool("SCREENING_ALLOW_UNDER_65_DISABILITY", True),
        allow_low_income_pathway=_env_bool("SCREENING_ALLOW_LOW_INCOME", False),
    )

    llm = LLMConfig(
        api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
        base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip(),
        model=os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.1-8b-instruct").strip(),
        temperature=_env_float("LLM_TEMPERATURE", 0.2),
        max_tokens=_env_int("LLM_MAX_TOKENS", 160),
        timeout_seconds=_env_float("LLM_TIMEOUT_SECONDS", 8.0),
        retry_limit=_env_int("LLM_RETRY_LIMIT", 1),
    )

    fallback_voice = os.getenv("TTS_FALLBACK_VOICE", "en-US-EmmaNeural").strip() or "en-US-EmmaNeural"
    tts = TTSConfig(
        provider=os.getenv("TTS_PROVIDER", "edge_tts").strip() or "edge_tts",
        api_key=os.getenv("TTS_API_KEY", "").strip(),
        voice_id=os.getenv("TTS_VOICE_ID", fallback_voice).strip() or fallback_voice,
        model=os.getenv("TTS_MODEL", "").strip(),
        language=os.getenv("TTS_LANGUAGE", "en-US").strip() or "en-US",
        speaking_rate=os.getenv("TTS_SPEAKING_RATE", "+20%").strip() or "+20%",
        pitch=os.getenv("TTS_PITCH", "+0Hz").strip() or "+0Hz",
        volume=os.getenv("TTS_VOLUME", "+0%").strip() or "+0%",
        streaming_enabled=_env_bool("TTS_STREAMING_ENABLED", True),
        timeout_seconds=_env_float("TTS_TIMEOUT", 10.0),
        retry_limit=_env_int("TTS_RETRY_LIMIT", 1),
        fallback_provider=os.getenv("TTS_FALLBACK_PROVIDER", "edge_tts").strip() or "edge_tts",
        fallback_voice=fallback_voice,
        custom_voice_authorized=_env_bool("CUSTOM_VOICE_AUTHORIZED", False),
    )

    stt = STTConfig(
        provider=os.getenv("STT_PROVIDER", "deepgram").strip() or "deepgram",
        model=os.getenv("STT_MODEL", "nova-3").strip() or "nova-3",
        deepgram_api_key=os.getenv("DEEPGRAM_API_KEY", "").strip(),
        device=os.getenv("STT_DEVICE", "cpu").strip() or "cpu",
        compute_type=os.getenv("STT_COMPUTE_TYPE", "int8").strip() or "int8",
        language=os.getenv("STT_LANGUAGE", "en-US").strip() or "en-US",
        beam_size=_env_int("STT_BEAM_SIZE", 1),
        timeout_seconds=_env_float("STT_TIMEOUT", 10.0),
        fallback_provider=os.getenv("STT_FALLBACK_PROVIDER", "vosk").strip() or "vosk",
        strict_deepgram=_env_bool("STT_STRICT_DEEPGRAM", False),
        sample_rate=_env_int("STT_SAMPLE_RATE", 16000),
        silence_timeout_ms=_env_int("STT_SILENCE_TIMEOUT_MS", 380),
        quick_word_timeout_ms=_env_int("STT_QUICK_WORD_TIMEOUT_MS", 240),
        endpointing_ms=_env_int("STT_ENDPOINTING_MS", 650),
        utterance_end_ms=_env_int("STT_UTTERANCE_END_MS", 1200),
        pre_roll_ms=_env_int("STT_PRE_ROLL_MS", 300),
        post_roll_ms=_env_int("STT_POST_ROLL_MS", 200),
        vad_rms_threshold=_env_float("STT_VAD_RMS_THRESHOLD", 200.0),
        barge_in_rms_threshold=_env_float("BARGE_IN_RMS_THRESHOLD", 380.0),
        barge_in_min_chars=_env_int("BARGE_IN_MIN_CHARS", 3),
        min_confidence=_env_float("STT_MIN_CONFIDENCE", 0.45),
        max_audio_queue_chunks=_env_int("MAX_AUDIO_QUEUE_CHUNKS", 100),
        session_timeout_seconds=_env_int("SESSION_TIMEOUT_SECONDS", 600),
    )

    profiles: dict[str, VoiceProfile] = {
        "default_synthetic": VoiceProfile(
            profile_id="default_synthetic",
            label=f"Emma — Conversational Female ({fallback_voice})",
            provider="edge_tts",
            voice_id=fallback_voice,
            language="en-US",
            authorized=True,
            is_custom=False,
            notes=(
                "Temporary licensed synthetic American English female voice for local testing "
                "(not a reproduction of the reference call voice)."
            ),
        ),
        "synthetic_ava": VoiceProfile(
            profile_id="synthetic_ava",
            label="Ava — Warm Caring Female (en-US-AvaNeural)",
            provider="edge_tts",
            voice_id="en-US-AvaNeural",
            language="en-US",
            authorized=True,
            is_custom=False,
            notes="Alternative licensed synthetic female voice for local comparison.",
        ),
        "synthetic_aria": VoiceProfile(
            profile_id="synthetic_aria",
            label="Aria — Clear Confident Female (en-US-AriaNeural)",
            provider="edge_tts",
            voice_id="en-US-AriaNeural",
            language="en-US",
            authorized=True,
            is_custom=False,
            notes="Alternative licensed synthetic female voice for local comparison.",
        ),
        "voice_a": VoiceProfile(
            profile_id="voice_a",
            label="Voice A (Reference Recording 1 - Custom)",
            provider=os.getenv("VOICE_A_PROVIDER", "custom_http").strip() or "custom_http",
            voice_id=os.getenv("VOICE_A_VOICE_ID", "").strip(),
            language=tts.language,
            model=os.getenv("VOICE_A_MODEL", tts.model).strip(),
            authorized=_env_bool("VOICE_A_AUTHORIZED", False) and tts.custom_voice_authorized,
            is_custom=True,
            notes="Separate profile for Reference Source A. Disabled until authorized.",
        ),
        "voice_b": VoiceProfile(
            profile_id="voice_b",
            label="Voice B (Reference Recording 2 - Custom)",
            provider=os.getenv("VOICE_B_PROVIDER", "custom_http").strip() or "custom_http",
            voice_id=os.getenv("VOICE_B_VOICE_ID", "").strip(),
            language=tts.language,
            model=os.getenv("VOICE_B_MODEL", tts.model).strip(),
            authorized=_env_bool("VOICE_B_AUTHORIZED", False) and tts.custom_voice_authorized,
            is_custom=True,
            notes="Separate profile for Reference Source B. Disabled until authorized.",
        ),
    }

    campaign = CampaignConfig(
        name="default",
        company_name=company_name,
        bot_name=bot_name,
        max_clarification_retries=_env_int("MAX_CLARIFICATION_RETRIES", 2),
        max_silence_prompts=_env_int("MAX_SILENCE_PROMPTS", 2),
        silence_timeout_ms=stt.silence_timeout_ms,
        screening=screening,
        llm=llm,
        tts=tts,
        stt=stt,
    )
    return campaign, profiles


class CampaignStore:
    """Thread-safe atomic campaign configuration store."""

    def __init__(self, default_campaign: CampaignConfig) -> None:
        self._lock = threading.RLock()
        self._campaigns: dict[str, CampaignConfig] = {
            default_campaign.name: default_campaign
        }
        self._active_name: str = default_campaign.name

    def get(self, name: Optional[str] = None) -> CampaignConfig:
        with self._lock:
            target = name or self._active_name
            cfg = self._campaigns.get(target) or self._campaigns[self._active_name]
            return copy.deepcopy(cfg)

    def list_public(self) -> dict[str, dict[str, Any]]:
        """Return sanitized campaign configs (never expose API keys)."""
        with self._lock:
            out: dict[str, dict[str, Any]] = {}
            for name, cfg in self._campaigns.items():
                out[name] = {
                    "name": cfg.name,
                    "company_name": cfg.company_name,
                    "bot_name": cfg.bot_name,
                    "greeting_template": cfg.greeting_template,
                    "medicare_question": cfg.medicare_question,
                    "age_question": cfg.age_question,
                    "transfer_consent_question": cfg.transfer_consent_question,
                    "max_clarification_retries": cfg.max_clarification_retries,
                    "max_silence_prompts": cfg.max_silence_prompts,
                    "silence_timeout_ms": cfg.silence_timeout_ms,
                    "screening": {
                        "enabled": cfg.screening.enabled,
                        "compliance_approved": cfg.screening.compliance_approved,
                        "min_age": cfg.screening.min_age,
                        "max_age": cfg.screening.max_age,
                        "allow_under_65_disability": cfg.screening.allow_under_65_disability,
                        "allow_low_income_pathway": cfg.screening.allow_low_income_pathway,
                    },
                    "llm": {
                        "model": cfg.llm.model,
                        "temperature": cfg.llm.temperature,
                        "max_tokens": cfg.llm.max_tokens,
                        "timeout_seconds": cfg.llm.timeout_seconds,
                        "retry_limit": cfg.llm.retry_limit,
                        "api_key_configured": bool(cfg.llm.api_key and cfg.llm.api_key != "NOT_SET"),
                    },
                    "tts": {
                        "provider": cfg.tts.provider,
                        "voice_id": cfg.tts.voice_id,
                        "speaking_rate": cfg.tts.speaking_rate,
                        "pitch": cfg.tts.pitch,
                        "volume": cfg.tts.volume,
                        "custom_voice_authorized": cfg.tts.custom_voice_authorized,
                        "fallback_provider": cfg.tts.fallback_provider,
                        "fallback_voice": cfg.tts.fallback_voice,
                    },
                    "stt": {
                        "provider": cfg.stt.provider,
                        "model": cfg.stt.model,
                        "fallback_provider": cfg.stt.fallback_provider,
                        "strict_deepgram": cfg.stt.strict_deepgram,
                        "endpointing_ms": cfg.stt.endpointing_ms,
                        "utterance_end_ms": cfg.stt.utterance_end_ms,
                        "deepgram_key_configured": bool(cfg.stt.deepgram_api_key),
                    },
                    "active": name == self._active_name,
                }
            return out

    def upsert(self, new_cfg: CampaignConfig, set_active: bool = True) -> None:
        with self._lock:
            self._campaigns[new_cfg.name] = new_cfg
            if set_active:
                self._active_name = new_cfg.name
