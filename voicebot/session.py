"""Shared conversation orchestration, extracted without changing browser policy.

No FastAPI, WebSocket, app singleton, listener, or telephony dependency lives here.
The existing session command/event vocabulary is retained for compatibility;
telephone readiness, PCM playout, and call lifecycle are intentionally not added.
"""
from __future__ import annotations

import asyncio
import anyio
from collections import deque
from dataclasses import dataclass
from typing import Any, Optional, Callable, Awaitable
import copy
import json
import logging
import re
import time

from .config import CampaignConfig, STTConfig
from .models import ConversationState, CustomerIntent, FinalOutcome, SessionContext, TurnPhase
from .nlu import detect_global_intent
from .monitoring import MetricsCollector
from .state_machine import ConversationEngine
from .stt import (STTResult, VoskModelManager, VoskSTTSession, _BaseDeepgramClient,
                  compute_rms, validate_pcm16_chunk)
from .tts import TTSManager, format_for_tts, sanitize_for_tts, split_tts_sentences
from .turn_completion import (assess_utterance_completeness, is_immediate_stop_or_optout,
                              merge_transcript_segments)
from .timing import PipelineTrace, elapsed_ms
from .smart_mic import SmartMicrophone, MicSettings, profile_settings, pipeline_settings
from .session_ports import SessionTransport, TransportClosed

logger = logging.getLogger("voicebot")
_QUICK_WORDS = {"yes", "no", "yeah", "yep", "nah", "nope", "sure", "okay", "ok", "right", "correct"}


@dataclass(frozen=True)
class SessionServices:
    """Explicit application-owned dependencies; the session closes only its own work.

    Factories are late-bound by the composition root, preserving provider replacement
    and allowing completely synthetic services without changing module globals here.
    """
    get_campaign: Callable[[], CampaignConfig]
    engine: ConversationEngine
    tts_manager: TTSManager
    metrics: MetricsCollector
    vosk_manager: VoskModelManager
    create_stt: Callable[..., _BaseDeepgramClient]
    create_microphone: Callable[..., SmartMicrophone]
    prewarm: Callable[..., Awaitable[None]]
    run_guard: Callable[[Awaitable[None]], Awaitable[None]] | None = None
    terminal_handler: Callable[[str], Awaitable[bool]] | None = None


class ConversationSession:
    """Single-use session with isolated queues, epochs, context and child tasks."""
    def __init__(self, services: SessionServices) -> None:
        self.services = services
        self._started = False

    async def run(self, transport: SessionTransport, client_id: str, *, session_id: str | None = None) -> None:
        if self._started:
            raise RuntimeError("A ConversationSession cannot be reused")
        self._started = True
        operation = self._run(transport, client_id, session_id=session_id)
        if self.services.run_guard is not None:
            await self.services.run_guard(operation)
        else:
            await operation

    async def _run(self, transport: SessionTransport, client_id: str, *, session_id: str | None = None) -> None:
        services = self.services
        engine, tts_manager = services.engine, services.tts_manager
        metrics, vosk_manager = services.metrics, services.vosk_manager
        create_deepgram_client = services.create_stt
        SmartMicrophone = services.create_microphone
        _precache_static_phrases = services.prewarm

        async def deliver_synthesis(result, generation_id):
            # Optional metadata-aware output. Legacy browser bytes stay identical.
            deliver = getattr(transport, "send_encoded_audio", None)
            if deliver is None:
                await transport.send_audio(result.audio_bytes)
            else:
                await deliver(result.audio_bytes, content_type=result.content_type,
                              provider=result.provider_used, voice=result.voice_id_used,
                              generation_id=generation_id)

        await transport.open()
        trace = PipelineTrace()
        trace.mark("session_initialization_started")
        metrics.session_started()

        campaign = services.get_campaign()
        demo_interims = demo_finals = 0
        demo_tts_first_byte_ms = None
        demo_end_reason = 'not_observed'
        ctx = SessionContext(client_id=client_id, campaign_snapshot=campaign)
        if session_id is not None:
            ctx.session_id = session_id
        stt_session = VoskSTTSession(None, campaign.stt.sample_rate, campaign.stt)
        config_received = False
        initiation_mode = "user_first"  # Legacy clients stay silent; browser explicitly opts into bot-first.
        startup_ready_epoch = -1
        microphone_ready_epoch = -1
        introduction_epoch = -1
        introduction_task = None
        introduction_in_progress = False
        caller_only_audio = bool(getattr(transport, 'caller_only_audio', False))
        priority_stop_pending = False
        priority_stop_revision = 0

        utterance_queue: asyncio.Queue[Optional[tuple[str, bool, float, int, str]]] = asyncio.Queue(maxsize=32)
        audio_queue: asyncio.Queue[tuple[Optional[bytes], float, Optional[float]]] = asyncio.Queue(maxsize=campaign.stt.max_audio_queue_chunks)
        session_epoch = 0
        connection_epoch = 0
        reconnect_attempts = 0
        reconnect_task = None
        engine_task = None
        last_speech_end = None
        active_speech_end = None
        last_browser_speech_end = None
        active_browser_speech_end = None
        incoming_capture_ms = None
        first_meaningful_audio = False
        last_input_voice_mono = 0.0
        pending_voice_chunks = 0
        smart_enabled = False  # Browser opts in; legacy audio clients retain their protocol.
        smart_settings = pipeline_settings()
        mic_muted = False
        ptt_pressed = False
        mic_reset_epoch = 0
        mic_calibration_epoch = 0
        mic_quality_reset_epoch = 0
        echo_tail_ms = 250
        smart_final_wait_until = 0.0
        smart_last_gate_end = 0.0
        smart_snapshot = {}
        review_speech = False
        review_text = ""
        review_revision = 0
        microphone_queue = asyncio.Queue(maxsize=24)
        audio_dropped = 0
        background_tasks: set[asyncio.Task] = set()

        def background(coro):
            task = asyncio.create_task(coro)
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)
            return task

        playback_done_event = asyncio.Event()
        silence_timer_task: Optional[asyncio.Task] = None
        continuation_timer_task: Optional[asyncio.Task] = None
        inactivity_task: Optional[asyncio.Task] = None
        active_speak_task: Optional[asyncio.Task] = None

        accumulated_words: list[str] = []
        speech_rate = campaign.tts.speaking_rate
        is_bot_speaking = False
        active_audio_dispatched = False
        pending_response_generating = False
        pending_response_cancel_event = asyncio.Event()
        disconnected_cleanly = False
        interruption_count = 0
        interruption_reason = "None"
        interaction_mode = "turn_taking"  # "turn_taking" or "full_duplex"
        diagnostics_mode = False
        strict_deepgram = campaign.stt.strict_deepgram
        current_sample_rate = campaign.stt.sample_rate
        current_endpointing_ms = campaign.stt.endpointing_ms
        current_utterance_end_ms = campaign.stt.utterance_end_ms
        packets_rx = 0
        echo_guard_until = 0.0
        sustained_barge_chunks = 0
        last_intent = "-"
        last_stt_conf: Optional[float] = None
        last_raw_transcript = "-"
        last_interpreted_candidate = "-"
        last_contextual_correction = False
        last_confirmation_required = False
        last_voice_id = campaign.tts.fallback_voice
        last_tts_provider = campaign.tts.provider
        last_tts_fallback = False
        last_tts_status = "Ready"
        last_tts_cached = False
        last_tts_cache_summary = "-"
        last_tts_first_audio_ms = 0.0
        last_stt_latency_ms = 0.0
        last_eos_latency_ms = 0.0
        last_endpointing_latency_ms = 0.0
        last_stt_finalization_ms = 0.0
        last_llm_latency_ms = 0.0
        last_engine_latency_ms = 0.0
        last_browser_playback_ms = 0.0
        last_server_eos_to_audio_ms = 0.0
        last_voice_to_voice_ms: Optional[float] = None
        complete_response_latency_ms: Optional[float] = None
        first_turn_latency_ms: Optional[float] = None
        last_response_mode = "cached_template"
        last_spoken_preview = "-"
        last_utterance_duration_ms = 0.0
        last_turn_from_voice = False
        t_first_audio_sent_mono: Optional[float] = None
        active_audio_gen_id = 0

        # Adaptive turn-completion & segmentation state
        pending_utterance_text = ""
        pending_utterance_conf = 1.0
        pending_utterance_segs = 0
        pending_utterance_epoch = 0
        pending_utterance_from_voice = True
        pending_utterance_t_eos = 0.0
        continuation_started_mono = 0.0
        max_continuation_ms = 2400
        continuation_window_status = "Idle"
        turn_completion_reason = "-"
        combined_segments_count = 0
        stt_segment_id = 0
        detected_incomplete_sentence = False
        response_cancellation_reason = "None"
        speech_activity_active = False
        last_interim_text = "-"
        last_accumulated_final_text = "-"
        in_flight_utterance = ""
        in_flight_segs = 0

        pre_connect_audio_buffer: deque[tuple[Optional[bytes], float, Optional[float]]] = deque(maxlen=160)
        bg_stt_init_task: Optional[asyncio.Task] = None
        stt_init_lock = asyncio.Lock()
        requested_stt_provider = campaign.stt.provider
        requested_stt_model = campaign.stt.model
        active_stt_provider = "connecting" if campaign.stt.provider == "deepgram" else "vosk"
        active_stt_model = campaign.stt.model
        stt_conn_status = "Connecting"
        stt_fallback_reason = ""
        dg_request_id = ""
        dg_http_status: Optional[int] = None
        dg_error_code = ""
        dg_client: Optional[_BaseDeepgramClient] = None
        last_error = ""

        def _compute_session_ui_status() -> str:
            if stt_conn_status == "Reconnecting":
                return "Reconnecting"
            if active_stt_provider == "none":
                return "Disconnected"
            if active_stt_provider == "connecting" or stt_conn_status == "Connecting":
                return "Connecting"
            if is_bot_speaking:
                return "Speaking"
            if initiation_mode == "bot_first" and (introduction_epoch != session_epoch or introduction_in_progress):
                return "Preparing introduction"
            if ctx.turn_phase == TurnPhase.USER_SPEAKING:
                return "Speech detected"
            if ctx.turn_phase == TurnPhase.FINALIZING_TRANSCRIPT:
                return "Finalizing"
            if ctx.turn_phase in {TurnPhase.PROCESSING, TurnPhase.GENERATING_RESPONSE}:
                return "Processing"
            if packets_rx == 0 and ctx.turn_id == 0:
                return "Ready"
            return "Listening"

        async def send_json(payload: dict[str, Any]) -> None:
            try:
                await transport.send_event(payload)
            except Exception:
                pass

        async def push_state(latency_ms: Optional[float] = None, extra: Optional[dict] = None) -> None:
            payload: dict[str, Any] = {
                "type": "state",
                **({'demo_diagnostics': {'interim_events': demo_interims, 'final_events': demo_finals,
                    'tts_first_byte_ms': demo_tts_first_byte_ms,
                    'interaction_mode': interaction_mode, 'termination_reason': demo_end_reason}}
                   if campaign.natural_demo else {}),
                "session_id": ctx.session_id,
                "listening_epoch": session_epoch,
                "active_user_utterance_id": pending_utterance_epoch,
                "active_playback_generation": active_audio_gen_id if is_bot_speaking else None,
                "queue_size": audio_queue.qsize(),
                "audio_dropped": audio_dropped,
                "smart_microphone": smart_snapshot,
                "pipeline_trace": list(trace.events),
                "latency_basis": "browser_playback_estimate" if last_voice_to_voice_ms is not None else "awaiting_playback",
                "server_eos_to_audio_ms": last_server_eos_to_audio_ms if active_speech_end is not None else None,
                "state": ctx.state.value,
                "turn_phase": ctx.turn_phase.value,
                "session_ui_status": _compute_session_ui_status(),
                "session_epoch":session_epoch,"initiation_mode":initiation_mode,
                "introduction_started":introduction_epoch==session_epoch,
                "turn_id": ctx.turn_id,
                "generation_id": ctx.generation_id,
                "interaction_mode": interaction_mode,
                "diagnostics_mode": diagnostics_mode,
                "strict_deepgram": strict_deepgram,
                "packets_rx": packets_rx,
                "detected_intent": last_intent,
                "requested_stt_provider": requested_stt_provider,
                "requested_stt_model": requested_stt_model,
                "stt_provider": active_stt_provider,
                "stt_model": active_stt_model,
                "stt_conn_status": stt_conn_status,
                "stt_fallback_reason": stt_fallback_reason,
                "dg_request_id": dg_request_id,
                "dg_http_status": dg_http_status,
                "dg_error_code": dg_error_code,
                "stt_latency_ms": round(last_stt_latency_ms, 1),
                "eos_latency_ms": round(last_eos_latency_ms, 1),
                "endpointing_latency_ms": round(last_endpointing_latency_ms, 1),
                "stt_finalization_ms": round(last_stt_finalization_ms, 1),
                "llm_latency_ms": round(last_llm_latency_ms, 1),
                "engine_latency_ms": round(last_engine_latency_ms, 2),
                "browser_playback_ms": round(last_browser_playback_ms, 1),
                "voice_to_voice_ms": round(last_voice_to_voice_ms, 1) if last_voice_to_voice_ms is not None else None,
                "complete_response_latency_ms": (
                    round(complete_response_latency_ms, 1)
                    if complete_response_latency_ms is not None
                    else (round(last_voice_to_voice_ms, 1) if last_voice_to_voice_ms is not None else None)
                ),
                "first_turn_latency_ms": round(first_turn_latency_ms, 1) if first_turn_latency_ms is not None else None,
                "endpointing_ms": current_endpointing_ms,
                "utterance_end_ms": current_utterance_end_ms,
                "pending_utterance_buffer": pending_utterance_text or "-",
                "interim_transcription": last_interim_text,
                "accumulated_final_transcription": last_accumulated_final_text,
                "speech_activity": speech_activity_active,
                "continuation_window_status": continuation_window_status,
                "turn_completion_reason": turn_completion_reason,
                "combined_segments_count": combined_segments_count,
                "stt_segment_id": stt_segment_id,
                "detected_incomplete_sentence": detected_incomplete_sentence,
                "response_cancellation_reason": response_cancellation_reason,
                "response_mode": last_response_mode,
                "spoken_text_preview": last_spoken_preview,
                "tts_cache_summary": last_tts_cache_summary,
                "utterance_duration_ms": round(last_utterance_duration_ms, 1),
                "technical_retries": ctx.technical_retry_count,
                "raw_transcript": last_raw_transcript,
                "interpreted_candidate": last_interpreted_candidate,
                "contextual_correction_applied": last_contextual_correction,
                "confirmation_required": last_confirmation_required,
                "confirmed_fields": f"cov={ctx.coverage.value}, age={ctx.age}, perm={ctx.permission_to_continue}",
                "clarification_reason": ctx.clarification_reason or "-",
                "clarification_retries": ctx.clarification_count,
                "last_bot_response": ctx.last_bot_utterance or "-",
                "selected_voice_profile": ctx.voice_profile_id,
                "speech_rate": speech_rate,
                "stt_confidence": round(last_stt_conf, 2) if last_stt_conf is not None else None,
                "active_voice_id": last_voice_id,
                "tts_provider": last_tts_provider,
                "tts_fallback": last_tts_fallback,
                "tts_status": last_tts_status,
                "tts_cached": last_tts_cached,
                "first_audio_ms": round(last_tts_first_audio_ms, 1),
                "interruption_count": interruption_count,
                "interruption_reason": interruption_reason,
                "last_error": last_error,
                "final_outcome": ctx.final_outcome.value if ctx.final_outcome else None,
                "screening_outcome": (
                    ctx.screening_evaluation.outcome.value if ctx.screening_evaluation else None
                ),
                "transfer_consent": ctx.transfer_consent,
                "stt_status": f"{active_stt_provider} ({active_stt_model})",
            }
            if latency_ms is not None:
                payload["latency_ms"] = round(latency_ms, 1)
            if extra:
                payload.update(extra)
            await send_json(payload)

        def _snapshot_ctx(source: SessionContext) -> SessionContext:
            saved_camp = source.campaign_snapshot
            source.campaign_snapshot = None
            snap = copy.deepcopy(source)
            source.campaign_snapshot = saved_camp
            snap.campaign_snapshot = saved_camp
            return snap

        def _restore_ctx(target: SessionContext, snap: SessionContext) -> None:
            saved_camp = target.campaign_snapshot
            generation, turn_id = target.generation_id, target.turn_id
            target.__dict__.update(snap.__dict__)
            target.generation_id = max(generation, target.generation_id)
            target.turn_id = max(turn_id, target.turn_id)
            target.campaign_snapshot = saved_camp

        def rollback_pending(snap: SessionContext) -> None:
            # A new identity/hearing question must not erase an already confirmed answer.
            # Corrections and continuations instead reparse the complete merged utterance.
            latest_intent = detect_global_intent(pending_utterance_text)
            preserve = latest_intent in {
                CustomerIntent.IDENTITY_QUESTION, CustomerIntent.PURPOSE_QUESTION,
                CustomerIntent.CANNOT_HEAR, CustomerIntent.REPEAT_REQUEST,
                CustomerIntent.AUDIO_TOO_QUIET, CustomerIntent.SPEAK_CLEARER,
            } and (ctx.coverage != snap.coverage or ctx.age != snap.age)
            confirmed = {key: getattr(ctx, key) for key in (
                "coverage", "age", "age_is_future", "age_ambiguous", "has_medicare_card",
                "disability_medicare_voluntary", "low_income_voluntary", "screening_evaluation",
                "state", "last_question_id",
            )} if preserve and ctx.final_outcome is None else {}
            _restore_ctx(ctx, snap)
            for key, value in confirmed.items():
                setattr(ctx, key, value)

        async def cancel_bot_speech(reason: str = "barge_in") -> None:
            nonlocal active_speak_task, is_bot_speaking, active_audio_dispatched
            nonlocal interruption_count, interruption_reason, response_cancellation_reason
            t0 = time.perf_counter()
            interruption_count += 1
            interruption_reason = reason
            response_cancellation_reason = reason
            gen_id = ctx.next_generation()
            trace.mark("response_cancelled", ctx.turn_id, gen_id, reason=reason)
            if engine_task and not engine_task.done():
                engine_task.cancel()
            if active_speak_task and not active_speak_task.done():
                active_speak_task.cancel()
                try:
                    await active_speak_task
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
            is_bot_speaking = False
            active_audio_dispatched = False
            ctx.turn_phase = TurnPhase.WAITING_FOR_USER
            playback_done_event.set()
            await send_json({"type": "ctrl", "action": "stop_playback", "generation_id": gen_id})
            await send_json({"type": "ctrl", "action": "listening"})
            await push_state()
            metrics.record_barge_in((time.perf_counter() - t0) * 1000.0)
            logger.info("Barge-in cancelled speech (%s) gen=%d", reason, gen_id)

        async def speak_text(
            text: str,
            gen_id: int,
            t_eos: float,
            from_voice: bool,
            clean_bot_text: str,
            turn_ms: float,
            user_utterance: str = "",
        ) -> bool:
            """Synthesize and stream bot speech.

            Returns True if speech/response was dispatched to the client, or False if
            cancelled pre-audio because the user continued speaking.
            """
            nonlocal is_bot_speaking, active_audio_dispatched, last_voice_id, last_tts_provider
            nonlocal last_tts_fallback, last_tts_status, last_tts_cached, last_tts_cache_summary
            nonlocal last_tts_first_audio_ms, last_error, echo_guard_until, last_spoken_preview
            nonlocal demo_tts_first_byte_ms
            nonlocal last_server_eos_to_audio_ms, last_voice_to_voice_ms, complete_response_latency_ms
            nonlocal first_turn_latency_ms, t_first_audio_sent_mono, active_audio_gen_id
            trace.mark("tts_request_started", ctx.turn_id, gen_id)
            clean = sanitize_for_tts(text)
            if not clean:
                return False
            active_audio_gen_id = gen_id
            t_first_audio_sent_mono = None
            playback_done_event.clear()
            last_spoken_preview = format_for_tts(clean)

            # Aura streams the complete short response, preserving sentence prosody.
            # Legacy transports retain their existing sentence batching.
            sentences = [clean] if campaign.natural_demo and len(clean) <= 2000 else split_tts_sentences(clean)
            if not sentences:
                sentences = [clean]

            # Pre-start background synthesis for sentence 2+ while sentence 1 streams incrementally!
            tail_tasks = [
                asyncio.create_task(
                    tts_manager.synthesize(
                        sentence,
                        profile_id=ctx.voice_profile_id,
                        rate=speech_rate,
                    )
                )
                for sentence in sentences[1:]
            ]

            total_bytes = 0
            cache_hits = 0
            spoken_parts: list[str] = []
            was_cancelled = False
            dispatched_header = False

            async def _dispatch_bot_header() -> None:
                nonlocal dispatched_header, is_bot_speaking, active_audio_dispatched
                if dispatched_header:
                    return
                dispatched_header = True
                active_audio_dispatched = True
                ctx.turn_phase = TurnPhase.GENERATING_RESPONSE
                if from_voice and user_utterance:
                    await send_json({"type": "transcript", "speaker": "user", "text": user_utterance})
                await send_json({"type": "transcript", "speaker": "bot", "text": clean_bot_text})
                await send_json({"type": "ctrl", "action": "generation", "generation_id": gen_id,
                                 "from_voice": from_voice, "speech_end_browser_ms": active_browser_speech_end})
                await send_json({"type": "ctrl", "action": "processing"})
                await push_state(latency_ms=turn_ms)

            try:
                # Sentence 0: stream frame-aligned MP3 chunks (mic stays open until first audio dispatches!)
                first_sent_seen = False
                async for res0 in tts_manager.synthesize_incremental(
                    sentences[0],
                    profile_id=ctx.voice_profile_id,
                    rate=speech_rate,
                ):
                    if gen_id != ctx.generation_id or (
                        from_voice and not is_bot_speaking and pending_response_cancel_event.is_set()
                    ):
                        for pt in tail_tasks:
                            if not pt.done():
                                pt.cancel()
                        return False
                    if not first_sent_seen:
                        first_sent_seen = True
                        if res0.spoken_text:
                            spoken_parts.append(res0.spoken_text)
                        if res0.cached:
                            cache_hits += 1
                        last_voice_id = res0.voice_id_used or last_voice_id
                        last_tts_provider = res0.provider_used
                        last_tts_fallback = res0.fallback_used
                        last_tts_cached = res0.cached
                        last_tts_first_audio_ms = res0.first_audio_latency_ms
                        if campaign.natural_demo:
                            demo_tts_first_byte_ms = getattr(res0, 'first_byte_latency_ms', None)
                        trace.mark("first_valid_audio_available", ctx.turn_id, gen_id, cached=res0.cached)
                        last_tts_cache_summary = "Hit" if res0.cached else "Miss"
                        last_tts_status = "Cached" if res0.cached else ("Fallback" if res0.fallback_used else "Streaming OK")
                        metrics.record_tts_first_audio(res0.first_audio_latency_ms)
                        if res0.error:
                            last_error = res0.error
                            await send_json({"type": "error", "message": res0.error})

                    if res0.audio_bytes:
                        if not dispatched_header:
                            await _dispatch_bot_header()
                        total_bytes += len(res0.audio_bytes)
                        if t_first_audio_sent_mono is None:
                            t_first_audio_sent_mono = time.monotonic()
                            trace.mark("first_audio_dispatched", ctx.turn_id, gen_id)
                            last_server_eos_to_audio_ms = elapsed_ms(active_speech_end, t_first_audio_sent_mono) or 0.0
                            # Complete latency is unknown until browser playback evidence arrives.
                            last_voice_to_voice_ms = None
                            complete_response_latency_ms = None
                        if active_speech_end is not None:
                            metrics.record_eos_to_first_audio(last_server_eos_to_audio_ms, cached=res0.cached)
                        await deliver_synthesis(res0, gen_id)

                    if spoken_parts:
                        last_spoken_preview = " ".join(spoken_parts)

                if not dispatched_header:
                    if from_voice and pending_response_cancel_event.is_set():
                        for pt in tail_tasks:
                            if not pt.done():
                                pt.cancel()
                        return False
                    await _dispatch_bot_header()

                if first_sent_seen:
                    await push_state(
                        extra={
                            "first_audio_ms": round(last_tts_first_audio_ms, 1),
                        }
                    )

                # Sentence 1..N: already synthesized concurrently in background!
                for idx, task in enumerate(tail_tasks, start=1):
                    if gen_id != ctx.generation_id:
                        for pending_t in tail_tasks[idx - 1 :]:
                            if not pending_t.done():
                                pending_t.cancel()
                        return not caller_only_audio
                    res = await task
                    if gen_id != ctx.generation_id:
                        for pending_t in tail_tasks[idx:]:
                            if not pending_t.done():
                                pending_t.cancel()
                        return not caller_only_audio
                    if res.spoken_text:
                        spoken_parts.append(res.spoken_text)
                    if res.cached:
                        cache_hits += 1
                    last_voice_id = res.voice_id_used or last_voice_id
                    last_tts_provider = res.provider_used
                    last_tts_fallback = res.fallback_used
                    last_tts_cache_summary = (
                        "Hit"
                        if cache_hits == (idx + 1)
                        else ("Miss" if cache_hits == 0 else "Partial Hit")
                    )
                    if res.error:
                        last_error = res.error
                        await send_json({"type": "error", "message": res.error})
                    if res.audio_bytes:
                        total_bytes += len(res.audio_bytes)
                        await deliver_synthesis(res, gen_id)
                    if spoken_parts:
                        last_spoken_preview = " ".join(spoken_parts)
                    await push_state(
                        extra={
                            "gen_latency_ms": round(res.generation_latency_ms, 1),
                            "first_audio_ms": round(last_tts_first_audio_ms, 1),
                        }
                    )

                await send_json({"type": "ctrl", "action": "audio_end", "generation_id": gen_id})
                if total_bytes > 0 and gen_id == ctx.generation_id:
                    est_sec = min(45.0, max(total_bytes / 6000.0 + 3.0, 5.0))
                    try:
                        await asyncio.wait_for(playback_done_event.wait(), timeout=est_sec)
                    except asyncio.TimeoutError:
                        trace.mark("playback_ack_timeout", ctx.turn_id, gen_id)
                        await send_json({"type": "ctrl", "action": "stop_playback", "generation_id": gen_id})
                        if caller_only_audio:
                            await send_json({"type":"error", "message":"Telephone playback completion not confirmed"})
                            return False
                return (total_bytes > 0 and gen_id == ctx.generation_id and playback_done_event.is_set()) if caller_only_audio else True
            except asyncio.CancelledError:
                was_cancelled = True
                for pending_t in tail_tasks:
                    if not pending_t.done():
                        pending_t.cancel()
                raise
            except Exception as exc:
                metrics.record_error()
                last_tts_status = "Error"
                last_error = f"TTS failure: {exc}"
                if not dispatched_header:
                    await send_json({"type": "transcript", "speaker": "bot", "text": clean_bot_text})
                    await push_state(latency_ms=turn_ms)
                await send_json({"type": "error", "message": last_error})
                return False if caller_only_audio else dispatched_header
            finally:
                had_dispatched = active_audio_dispatched
                had_played = is_bot_speaking
                is_bot_speaking = False
                active_audio_dispatched = False
                if had_played:
                    echo_guard_until = time.monotonic() + echo_tail_ms / 1000
                    stt_session.reset()
                    preserve_caller = caller_only_audio or (campaign.natural_demo and interaction_mode == 'full_duplex')
                    if dg_client and not (preserve_caller and (was_cancelled or speech_activity_active)):
                        dg_client.reset_turn_buffers()
                if not was_cancelled and had_dispatched:
                    ctx.turn_phase = TurnPhase.WAITING_FOR_USER
                    await send_json({"type": "ctrl", "action": "listening"})
                    await push_state()

        async def start_speaking(
            text: str,
            t_eos: float,
            from_voice: bool,
            clean_bot_text: str,
            turn_ms: float,
            user_utterance: str = "",
        ) -> bool:
            nonlocal active_speak_task
            gen_id = ctx.next_generation()
            active_speak_task = asyncio.create_task(
                speak_text(text, gen_id, t_eos, from_voice, clean_bot_text, turn_ms, user_utterance)
            )
            try:
                return bool(await active_speak_task)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                return False

        async def _flush_pending_utterance(expected_epoch: int, reason_override: str = "") -> None:
            nonlocal pending_utterance_text, pending_utterance_segs, continuation_window_status
            nonlocal turn_completion_reason, continuation_timer_task, detected_incomplete_sentence
            if expected_epoch != pending_utterance_epoch:
                return
            text = pending_utterance_text.strip()
            segs = max(1, pending_utterance_segs)
            from_v = pending_utterance_from_voice
            t_eos = pending_utterance_t_eos or time.perf_counter()
            pending_utterance_text = ""
            pending_utterance_segs = 0
            continuation_timer_task = None
            if reason_override:
                turn_completion_reason = reason_override
            continuation_window_status = "Completed" if text else "Idle"
            detected_incomplete_sentence = False
            if text:
                trace.mark("completed_user_turn", ctx.turn_id, ctx.generation_id, segments=segs)
                # A single pending item coalesces continuations instead of playing queued introductions.
                while not utterance_queue.empty():
                    prior = utterance_queue.get_nowait()
                    if prior is not None:
                        text = merge_transcript_segments(prior[0], text)
                        segs += prior[3]
                utterance_queue.put_nowait((text, from_v, t_eos, segs, turn_completion_reason))

        def _schedule_continuation_timer(delay_ms: int) -> None:
            nonlocal continuation_timer_task, continuation_started_mono, continuation_window_status
            if continuation_timer_task and not continuation_timer_task.done():
                continuation_timer_task.cancel()
            now_mono = time.monotonic()
            if not continuation_started_mono:
                continuation_started_mono = now_mono
            elapsed_ms = (now_mono - continuation_started_mono) * 1000.0
            remaining_budget_ms = max(80.0, max_continuation_ms - elapsed_ms)
            eff_ms = min(float(delay_ms), remaining_budget_ms)
            expected_epoch = pending_utterance_epoch
            continuation_window_status = f"Active ({int(eff_ms)} ms)"

            async def _wait_and_flush() -> None:
                nonlocal continuation_started_mono
                try:
                    await asyncio.sleep(eff_ms / 1000.0)
                    # Provider interim events can arrive over a second after the PCM.
                    # Never expire a fragment's silence budget while real audio continues.
                    since_voice = time.monotonic() - last_input_voice_mono
                    if expected_epoch == pending_utterance_epoch and (
                        since_voice < .65 or (speech_activity_active and since_voice < 2.5)
                        or (smart_enabled and time.monotonic() < smart_final_wait_until)
                    ):
                        if since_voice < .65:
                            continuation_started_mono = time.monotonic()
                        _schedule_continuation_timer(250)
                        return
                    await _flush_pending_utterance(
                        expected_epoch,
                        reason_override="continuation_window_elapsed",
                    )
                except asyncio.CancelledError:
                    pass

            continuation_timer_task = asyncio.create_task(_wait_and_flush())

        async def _accept_finalized_segment(
            seg_text: str,
            seg_conf: float,
            seg_count: int,
            from_voice: bool,
            t_eos: float,
            rms_val: float = 0.0,
        ) -> None:
            nonlocal pending_utterance_text, pending_utterance_conf, pending_utterance_segs
            nonlocal pending_utterance_from_voice, pending_utterance_t_eos, continuation_started_mono
            nonlocal last_accumulated_final_text, combined_segments_count, detected_incomplete_sentence
            nonlocal turn_completion_reason, continuation_window_status, speech_activity_active, pending_utterance_epoch

            cleaned_seg = seg_text.strip()
            if not cleaned_seg:
                return
            pending_utterance_epoch += 1
            if not pending_utterance_text:
                continuation_started_mono = time.monotonic()
            pending_utterance_text = merge_transcript_segments(pending_utterance_text, cleaned_seg)
            pending_utterance_conf = seg_conf
            pending_utterance_segs += max(1, seg_count)
            pending_utterance_from_voice = from_voice
            pending_utterance_t_eos = t_eos

            last_accumulated_final_text = pending_utterance_text
            combined_segments_count = pending_utterance_segs

            assessment = assess_utterance_completeness(
                pending_utterance_text,
                ctx.state,
                has_active_interim=False,
                speech_active=speech_activity_active,
                disability_already_known=(ctx.disability_medicare_voluntary is not None),
            )
            detected_incomplete_sentence = assessment.is_incomplete
            turn_completion_reason = assessment.reason

            await send_json(
                {
                    "type": "stt",
                    "partial": "",
                    "final": pending_utterance_text,
                    "confidence": round(pending_utterance_conf, 2),
                    "vad": True,
                    "rms": round(rms_val, 1),
                    "packets_rx": packets_rx,
                }
            )

            # Explicit stop / DNC always wins immediately even during continuation accumulation
            if is_immediate_stop_or_optout(cleaned_seg) or assessment.is_immediate_stop:
                if continuation_timer_task and not continuation_timer_task.done():
                    continuation_timer_task.cancel()
                continuation_started_mono = 0.0
                await _flush_pending_utterance(
                    pending_utterance_epoch,
                    reason_override="immediate_stop_or_optout",
                )
                return

            if assessment.continuation_window_ms <= 0:
                if continuation_timer_task and not continuation_timer_task.done():
                    continuation_timer_task.cancel()
                continuation_started_mono = 0.0
                await _flush_pending_utterance(pending_utterance_epoch)
                return

            ctx.turn_phase = TurnPhase.FINALIZING_TRANSCRIPT
            _schedule_continuation_timer(assessment.continuation_window_ms)
            await push_state()

        async def flush_silence(timeout_sec: float) -> None:
            await asyncio.sleep(timeout_sec)
            if accumulated_words:
                full = " ".join(accumulated_words).strip()
                accumulated_words.clear()
                if full:
                    await _accept_finalized_segment(
                        full,
                        last_stt_conf or 1.0,
                        1,
                        True,
                        time.perf_counter(),
                    )

        async def inactivity_watcher() -> None:
            """Expire idle sessions without speaking unsolicited verbal reminders."""
            while True:
                await asyncio.sleep(max(.05, min(15.0, campaign.stt.session_timeout_seconds / 2)))
                if is_bot_speaking or ctx.on_hold:
                    continue
                idle_sec = time.time() - ctx.last_activity_at
                if idle_sec >= campaign.stt.session_timeout_seconds:
                    ctx.final_outcome = FinalOutcome.NO_RESPONSE
                    await send_json({"type": "meta", "final_outcome": FinalOutcome.NO_RESPONSE.value})
                    await utterance_queue.put(None)
                    return

        in_stt_init = False

        async def apply_deepgram_failure(err_msg: str) -> None:
            nonlocal active_stt_provider, active_stt_model, stt_conn_status, stt_fallback_reason, last_error
            nonlocal dg_request_id, dg_http_status, dg_error_code
            nonlocal stt_session
            if dg_client is not None:
                diag = dg_client.last_diagnostics
                dg_request_id = diag.request_id
                dg_http_status = diag.http_status
                dg_error_code = diag.err_code
            last_error = err_msg
            stt_fallback_reason = err_msg
            if strict_deepgram:
                active_stt_provider = "none"
                active_stt_model = "disconnected"
                stt_conn_status = "Connection Failed"
            else:
                stt_session = vosk_manager.create_session(current_sample_rate, campaign.stt)
                active_stt_provider = "vosk"
                active_stt_model = vosk_manager.model_name or "unavailable"
                stt_conn_status = "Offline Fallback (Vosk)"

        async def handle_dg_error(err_msg: str) -> None:
            nonlocal reconnect_task, reconnect_attempts, stt_conn_status, active_stt_provider
            await apply_deepgram_failure(err_msg)
            if not in_stt_init:
                await send_json({"type": "error", "message": err_msg})
                if reconnect_attempts < 2 and (reconnect_task is None or reconnect_task.done()):
                    stt_conn_status = "Reconnecting"
                    active_stt_provider = "connecting"
                    async def recover():
                        nonlocal reconnect_attempts
                        while reconnect_attempts < 2:
                            reconnect_attempts += 1
                            await asyncio.sleep(.25 * reconnect_attempts)
                            await _run_locked_stt_init(requested_stt_provider, requested_stt_model, current_sample_rate, True)
                            if dg_client and dg_client.connected:
                                return
                    reconnect_task = background(recover())
                await push_state()

        async def handle_dg_result(res: STTResult) -> None:
            nonlocal demo_interims, demo_finals
            if campaign.natural_demo:
                if res.is_final:
                    demo_finals += 1
                else:
                    demo_interims += 1
            nonlocal review_text, review_revision
            nonlocal smart_final_wait_until
            nonlocal last_stt_conf, last_stt_latency_ms, last_eos_latency_ms, last_utterance_duration_ms
            nonlocal speech_activity_active, last_interim_text, continuation_window_status
            nonlocal response_cancellation_reason, stt_segment_id, last_endpointing_latency_ms
            nonlocal last_stt_finalization_ms, pending_utterance_text, pending_utterance_segs, last_speech_end, last_browser_speech_end

            if interaction_mode == "turn_taking" and (is_bot_speaking or introduction_in_progress):
                return
            last_stt_latency_ms = res.latency_ms
            metrics.record_stt(res.latency_ms)

            if interaction_mode == "full_duplex" and (is_bot_speaking or caller_only_audio) and active_audio_dispatched:
                text_candidate = (res.partial or res.text or "").strip()
                if len(text_candidate) >= campaign.stt.barge_in_min_chars:
                    await cancel_bot_speech("voice_barge_in")

            if not res.is_final:
                speech_activity_active = bool(res.speech_detected or res.partial)
                if res.partial:
                    last_interim_text = res.partial
                    ctx.turn_phase = TurnPhase.USER_SPEAKING

                    # If response generation is pending pre-audio and caller continues speaking, cancel pending!
                    if (
                        pending_response_generating
                        and not is_bot_speaking
                        and len(res.partial.strip()) >= campaign.stt.barge_in_min_chars
                    ):
                        response_cancellation_reason = "user_continued_speaking"
                        pending_response_cancel_event.set()
                        if engine_task and not engine_task.done():
                            engine_task.cancel()
                        if active_audio_dispatched:
                            await send_json({"type": "ctrl", "action": "stop_playback", "generation_id": ctx.next_generation()})
                        if active_speak_task and not active_speak_task.done():
                            active_speak_task.cancel()

                    # If continuation timer is waiting and caller resumed speaking, extend cleanly
                    if continuation_timer_task and not continuation_timer_task.done():
                        continuation_timer_task.cancel()
                        continuation_window_status = "Extending (Speech Active)"
                        _schedule_continuation_timer(900)

                    trace.mark("interim_transcript", ctx.turn_id, ctx.generation_id)
                    await push_state()
                    await send_json(
                        {
                            "type": "stt",
                            "partial": res.partial,
                            "vad": True,
                            "rms": round(res.rms, 1),
                            "packets_rx": packets_rx,
                        }
                    )
                elif res.speech_detected and continuation_timer_task and not continuation_timer_task.done():
                    # SpeechStarted VAD onset during a pause keeps continuation window open
                    continuation_timer_task.cancel()
                    continuation_window_status = "Extending (VAD Active)"
                    _schedule_continuation_timer(900)
                    await push_state()
                return

            speech_activity_active = bool(smart_enabled and smart_snapshot.get("gate_state") in {"SPEECH_ACTIVE", "SPEECH_CANDIDATE"})
            last_interim_text = "-"
            if res.is_final and res.meaningful:
                # A prior fragment's timer must not beat the final transcript of a
                # newer local utterance. Only its own timestamp releases the wait.
                if res.speech_end_mono is not None and res.speech_end_mono >= smart_last_gate_end - .6:
                    smart_final_wait_until = 0.0
                trace.mark("final_transcript_segment", ctx.turn_id, ctx.generation_id,
                           speech_end_server_ms=(res.speech_end_mono-trace.started)*1000 if res.speech_end_mono is not None else None,
                           audio_end_seconds=res.audio_end_seconds)
                last_speech_end = res.speech_end_mono
                last_browser_speech_end = res.browser_speech_end_ms
                last_stt_conf = res.confidence
                last_eos_latency_ms = res.latency_ms
                last_endpointing_latency_ms = res.endpointing_latency_ms or res.latency_ms
                last_stt_finalization_ms = res.finalization_latency_ms or res.latency_ms
                last_utterance_duration_ms = res.utterance_duration_ms
                if res.segment_id:
                    stt_segment_id = max(stt_segment_id, res.segment_id)
                else:
                    stt_segment_id += 1

                full = res.text.strip()
                if not full:
                    return
                if is_immediate_stop_or_optout(full):
                    review_text = ""
                    review_revision += 1
                    await send_json({"type":"speech_review","revision":review_revision,"text":""})
                elif review_speech:
                    # No keyword deletion, speaker guess, or confirmed answer is
                    # created from audio in a user-declared ambiguous room.
                    review_text = merge_transcript_segments(review_text, full)
                    review_revision += 1
                    if len(review_text)>4000:
                        review_text=""
                        await send_json({"type":"speech_review","revision":review_revision,"text":"",
                                         "message":"Too much unreviewed speech. Please repeat your answer alone."})
                    else:
                        await send_json({"type":"speech_review","revision":review_revision,"text":review_text})
                    trace.mark("speech_held_for_review",ctx.turn_id,ctx.generation_id)
                    return

                # If a response was still synthesizing before first audio byte, cancel and combine!
                if pending_response_generating and not is_bot_speaking:
                    response_cancellation_reason = "user_continued_speaking"
                    pending_response_cancel_event.set()
                    pending_utterance_text = merge_transcript_segments(pending_utterance_text, full)
                    pending_utterance_segs += max(1, res.combined_segments)
                    if engine_task and not engine_task.done():
                        engine_task.cancel()
                    if active_audio_dispatched:
                        await send_json({"type": "ctrl", "action": "stop_playback", "generation_id": ctx.next_generation()})
                    if active_speak_task and not active_speak_task.done():
                        active_speak_task.cancel()
                    return

                await _accept_finalized_segment(
                    full,
                    res.confidence,
                    res.combined_segments,
                    True,
                    time.perf_counter(),
                    rms_val=res.rms,
                )

        async def init_stt_provider(
            provider_name: str,
            model_name: str,
            sr: int,
            emit_connecting: bool = False,
            api_key_override: Optional[str] = None,
            utterance_end_override: Optional[int] = None,
        ) -> None:
            nonlocal requested_stt_provider, requested_stt_model, current_sample_rate, in_stt_init
            nonlocal active_stt_provider, active_stt_model, stt_conn_status, stt_fallback_reason
            nonlocal dg_client, stt_session, dg_request_id, dg_http_status, dg_error_code, last_error
            nonlocal current_utterance_end_ms, connection_epoch

            connection_epoch += 1
            my_connection_epoch = connection_epoch
            in_stt_init = True
            try:
                requested_stt_provider = provider_name
                requested_stt_model = model_name
                current_sample_rate = sr
                if utterance_end_override is not None:
                    current_utterance_end_ms = utterance_end_override

                active_stt_provider = "connecting"
                stt_conn_status = "Connecting"
                if dg_client:
                    await dg_client.close()
                    dg_client = None

                if provider_name == "deepgram":
                    target_model = model_name or "nova-3"
                    if emit_connecting:
                        active_stt_provider = "connecting"
                        active_stt_model = target_model
                        stt_conn_status = "Connecting"
                        stt_fallback_reason = ""
                        await push_state()

                    effective_key = (
                        api_key_override
                        if api_key_override is not None
                        else campaign.stt.deepgram_api_key
                    )
                    if not effective_key:
                        dg_request_id = ""
                        dg_http_status = None
                        dg_error_code = "MISSING_API_KEY"
                        await apply_deepgram_failure(
                            "DEEPGRAM_API_KEY not configured in .env."
                        )
                        return

                    dg_cfg = STTConfig(
                        provider="deepgram",
                        model=target_model,
                        deepgram_api_key=effective_key,
                        strict_deepgram=strict_deepgram,
                        language=campaign.stt.language,
                        sample_rate=sr,
                        endpointing_ms=current_endpointing_ms,
                        utterance_end_ms=current_utterance_end_ms,
                        min_confidence=campaign.stt.min_confidence,
                        timeout_seconds=campaign.stt.timeout_seconds,
                    )
                    async def current_result(res):
                        if my_connection_epoch == connection_epoch:
                            await handle_dg_result(res)
                    async def current_error(message):
                        if my_connection_epoch == connection_epoch:
                            await handle_dg_error(message)
                    dg_client = create_deepgram_client(
                        effective_key,
                        dg_cfg,
                        on_result=current_result,
                        on_error=current_error,
                    )
                    if await dg_client.connect():
                        diag = dg_client.last_diagnostics
                        active_stt_provider = "deepgram"
                        active_stt_model = dg_cfg.model
                        stt_conn_status = "Connected"
                        trace.mark("stt_connection_established", ctx.turn_id, ctx.generation_id)
                        stt_fallback_reason = ""
                        dg_request_id = diag.request_id
                        dg_http_status = diag.http_status
                        dg_error_code = ""
                        last_error = ""
                    else:
                        await apply_deepgram_failure(dg_client.last_diagnostics.format_error())
                else:
                    stt_session = vosk_manager.create_session(sr, campaign.stt)
                    active_stt_provider = "vosk"
                    active_stt_model = vosk_manager.model_name or "unavailable"
                    stt_conn_status = "Connected (Offline Vosk)"
                    stt_fallback_reason = ""
                    dg_request_id = ""
                    dg_http_status = None
                    dg_error_code = ""
            finally:
                in_stt_init = False

        def maybe_start_introduction():
            nonlocal introduction_epoch, introduction_task, introduction_in_progress
            if (initiation_mode != "bot_first" or not config_received
                    or introduction_epoch == session_epoch
                    or startup_ready_epoch != session_epoch or microphone_ready_epoch != session_epoch
                    or not stt_conn_status.startswith("Connected") or ctx.final_outcome is not None):
                return
            # Claim before scheduling/awaiting: repeated readiness/config/reconnect events are harmless.
            introduction_epoch = session_epoch
            introduction_in_progress = True
            owner_epoch = session_epoch
            async def introduce():
                nonlocal introduction_in_progress
                try:
                    if owner_epoch != session_epoch:return
                    greeting=engine.start_session(ctx,campaign,user_first=False)
                    trace.mark("automatic_introduction_started",ctx.turn_id,ctx.generation_id)
                    # Uses the same incremental/cache path; never waits for batch prewarming.
                    await start_speaking(greeting.response_text,time.perf_counter(),False,
                                         sanitize_for_tts(greeting.response_text),0)
                finally:
                    if owner_epoch==session_epoch:
                        introduction_in_progress=False
                        await push_state()
            introduction_task=background(introduce())

        # Connect in the background; browser bot-first waits for the full readiness handshake.
        background(_precache_static_phrases(campaign, ctx.voice_profile_id, speech_rate))
        engine.start_session(ctx, campaign, user_first=True)

        async def bounded_finalize():
            nonlocal last_error
            if not dg_client or not dg_client.connected:
                return
            try:
                await asyncio.wait_for(dg_client.finalize(), 2.0)
            except asyncio.TimeoutError:
                last_error = "STT finalization send timed out; check provider connection"
                trace.mark("stt_finalize_timeout", ctx.turn_id, ctx.generation_id)
                await send_json({"type":"error", "message":last_error})

        async def _run_locked_stt_init(prov: str, mod: str, sr: int, emit_conn: bool) -> None:
            async with stt_init_lock:
                if (prov == "deepgram" and dg_client and dg_client.connected
                        and requested_stt_model == mod and current_sample_rate == sr
                        and dg_client._config.endpointing_ms == current_endpointing_ms):
                    await push_state()
                    maybe_start_introduction()
                    return
                await init_stt_provider(prov, mod, sr, emit_connecting=emit_conn)
                if active_stt_provider == "deepgram" and dg_client and dg_client.connected:
                    while pre_connect_audio_buffer:
                        chunk, received, browser_ms = pre_connect_audio_buffer.popleft()
                        if chunk is None:
                            await bounded_finalize()
                        else:
                            await dg_client.send_audio(chunk, received, browser_ms)
                else:
                    pre_connect_audio_buffer.clear()
                await push_state()
                maybe_start_introduction()

        if campaign.stt.provider == "deepgram" and bool(campaign.stt.deepgram_api_key):
            active_stt_provider = "connecting"
            active_stt_model = campaign.stt.model
            stt_conn_status = "Connecting"
            await push_state()
            await send_json({"type": "ctrl", "action": "listening"})
            async def initialize_if_unconfigured():
                # Let the browser's initial settings choose the first connection.
                # Legacy clients without a config frame still initialize automatically.
                await asyncio.sleep(.1)
                if not config_received:
                    await _run_locked_stt_init(campaign.stt.provider, campaign.stt.model, campaign.stt.sample_rate, False)
            bg_stt_init_task = background(initialize_if_unconfigured())
        else:
            await init_stt_provider(
                campaign.stt.provider,
                campaign.stt.model,
                campaign.stt.sample_rate,
                emit_connecting=False,
            )
            await push_state()
            await send_json({"type": "ctrl", "action": "listening"})

        async def receiver() -> None:
            nonlocal demo_end_reason
            nonlocal priority_stop_pending, priority_stop_revision, introduction_epoch
            nonlocal initiation_mode, startup_ready_epoch, microphone_ready_epoch, introduction_in_progress
            nonlocal review_speech, review_text, review_revision
            nonlocal silence_timer_task, continuation_timer_task, speech_rate, stt_session
            nonlocal disconnected_cleanly, strict_deepgram, interaction_mode, diagnostics_mode
            nonlocal packets_rx, sustained_barge_chunks, last_stt_conf, last_error
            nonlocal last_browser_playback_ms, last_voice_to_voice_ms, complete_response_latency_ms, first_turn_latency_ms
            nonlocal current_endpointing_ms, current_utterance_end_ms, pending_utterance_text
            nonlocal pending_utterance_segs, pending_utterance_epoch, continuation_started_mono
            nonlocal continuation_window_status, turn_completion_reason, combined_segments_count
            nonlocal detected_incomplete_sentence, response_cancellation_reason, last_interim_text
            nonlocal last_accumulated_final_text, last_spoken_preview, speech_activity_active
            nonlocal is_bot_speaking, bg_stt_init_task, session_epoch, audio_dropped, config_received, incoming_capture_ms, first_meaningful_audio
            nonlocal last_input_voice_mono, pending_voice_chunks
            nonlocal smart_enabled, smart_settings, mic_muted, ptt_pressed, mic_reset_epoch, echo_tail_ms, smart_final_wait_until, mic_calibration_epoch
            nonlocal mic_quality_reset_epoch
            try:
                while True:
                    message = await transport.receive()
                    if message.kind == "disconnect":
                        disconnected_cleanly = True
                        await utterance_queue.put(None)
                        break

                    if message.kind == "media_ready":
                        if message.epoch == session_epoch and message.input_ready and message.output_ready:
                            startup_ready_epoch = session_epoch
                            trace.mark("transport_media_ready", ctx.turn_id, ctx.generation_id)
                            maybe_start_introduction()
                        continue
                    if message.kind == "playout_complete":
                        if message.generation_id == active_audio_gen_id:
                            playback_done_event.set()
                            trace.mark("transport_playout_completed", ctx.turn_id, active_audio_gen_id)
                        continue
                    if message.kind == "transcript":
                        if (message.transcription_failed or message.ambiguous
                                or not campaign.stt.min_confidence <= message.confidence <= 1.0):
                            if campaign.internal_telephone_demo and not priority_stop_pending:
                                # An uncertainty observation is not a fabricated caller answer.
                                await utterance_queue.put(("", False, time.monotonic(), 0, "unreliable_input"))
                            continue

                    if message.kind in {"text", "command", "transcript"}:
                        raw = json.dumps(message.command) if message.kind == "command" else message.text
                        if raw == "__PLAYBACK_DONE__":
                            continue  # Untagged completion cannot release a newer generation.
                        try:
                            data = json.loads(raw)
                            if isinstance(data, dict):
                                msg_type = data.get("type")
                                if msg_type == 'demo_end' and campaign.natural_demo:
                                    demo_end_reason = 'user_end_requested'
                                    continue
                                if msg_type == "startup_ready":
                                    if (data.get("sessionEpoch")==session_epoch and data.get("microphoneReady") is True
                                            and data.get("playbackReady") is True):
                                        startup_ready_epoch=session_epoch
                                        trace.mark("browser_startup_ready",ctx.turn_id,ctx.generation_id)
                                        maybe_start_introduction()
                                    continue
                                if msg_type == "speech_review":
                                    if not review_speech or not review_text or data.get("revision")!=review_revision:
                                        continue
                                    if data.get("action") not in {"accept","retry"}:
                                        continue
                                    if data["action"]=="accept" and (speech_activity_active or smart_snapshot.get("gate_state") in {"SPEECH_ACTIVE","SPEECH_CANDIDATE","TRAILING_SILENCE"}):
                                        await send_json({"type":"error","message":"Wait until speaking has stopped before reviewing the complete answer."})
                                        continue
                                    accepted=review_text
                                    review_text="";review_revision+=1
                                    await send_json({"type":"speech_review","revision":review_revision,"text":""})
                                    if data["action"]=="accept":
                                        await _accept_finalized_segment(accepted,last_stt_conf,1,True,time.perf_counter())
                                    else:
                                        prompt="I couldn't tell which answer was yours. Please repeat your answer when the other person has finished speaking."
                                        background(start_speaking(prompt,time.perf_counter(),False,prompt,0))
                                    continue
                                if msg_type == "smart_mic":
                                    requested_pipeline = data.get("pipeline", smart_settings.pipeline)
                                    if requested_pipeline == "quiet_speech" and not getattr(transport, "supports_quiet_speech", False):
                                        await send_json({"type":"error", "message":"Quiet Speech is available only in the browser."})
                                        continue
                                    if config_received and requested_pipeline != smart_settings.pipeline and "quiet_speech" in {requested_pipeline, smart_settings.pipeline}:
                                        await send_json({"type":"error", "message":"End the session before changing the Quiet Speech profile."})
                                        continue
                                    requested_review=bool(data.get("reviewSpeech",review_speech))
                                    if requested_review!=review_speech:
                                        review_speech=requested_review
                                        review_text="";review_revision+=1
                                        await send_json({"type":"speech_review","revision":review_revision,"text":"",
                                                         "message":"Review enabled. Voice answers will wait here." if review_speech else "Review disabled; any unreviewed answer was discarded. Please repeat it."})
                                    echo_tail_ms = max(100, min(600, int(data.get("echoTailMs", echo_tail_ms))))
                                    smart_enabled = bool(data.get("enabled", smart_enabled))
                                    mic_muted = bool(data.get("muted", mic_muted))
                                    previous_ptt = ptt_pressed
                                    ptt_pressed = bool(data.get("pttPressed", ptt_pressed))
                                    previous_settings = smart_settings
                                    smart_settings = profile_settings(
                                        profile=data.get("profile", smart_settings.profile),
                                        strength=data.get("strength", None if "profile" in data else smart_settings.strength),
                                        enhancement=data.get("enhancement", ("none" if data.get("profile")=="legacy" else "gtcrn") if "profile" in data else smart_settings.enhancement),
                                        threshold=max(.4, min(.95, float(data.get("threshold", profile_settings(data["profile"]).threshold if "profile" in data else smart_settings.threshold)))),
                                        denoise=bool(data.get("denoise", smart_settings.denoise)),
                                        neural=bool(data.get("neural", smart_settings.neural)),
                                        push_to_talk=bool(data.get("pushToTalk", smart_settings.push_to_talk)),
                                        close_talk=bool(data.get("closeTalk", smart_settings.close_talk)),
                                        foreground_filter=data.get("foregroundFilter", None),
                                        adaptive_filter=data.get("adaptiveFilter", None),
                                    )
                                    # Explicit pipeline selection overrides stale experimental controls.
                                    mode = data.get("pipeline", previous_settings.pipeline)
                                    if mode != "custom":
                                        options = vars(smart_settings).copy()
                                        options.pop("pipeline", None)
                                        smart_settings = pipeline_settings(mode, **options)
                                        if mode != "experimental":
                                            smart_enabled = True
                                            data["calibrate"] = False
                                    if mode != previous_settings.pipeline:
                                        mic_quality_reset_epoch += 1
                                    if data.get("calibrate"):
                                        mic_calibration_epoch += 1
                                    if data.get("reset") or data.get("calibrate") or mic_muted or smart_settings != previous_settings:
                                        mic_reset_epoch += 1
                                        smart_final_wait_until = 0.0
                                        # Drop unsent capture on explicit controls. Already accepted
                                        # provider audio still receives its final recognition event.
                                        while not microphone_queue.empty():
                                            microphone_queue.get_nowait()
                                        while not audio_queue.empty():
                                            audio_queue.get_nowait()
                                        pre_connect_audio_buffer.clear()
                                        speech_activity_active = False
                                        if smart_snapshot.get("gate_state") in {"SPEECH_ACTIVE", "TRAILING_SILENCE"}:
                                            if dg_client and dg_client.connected:
                                                await bounded_finalize()
                                    await push_state()
                                    if previous_ptt and not ptt_pressed and smart_settings.push_to_talk:
                                        await microphone_queue.put((b'', time.monotonic(), incoming_capture_ms, mic_reset_epoch, False))
                                    continue
                                if msg_type == "audio_frame":
                                    incoming_capture_ms = float(data["captured_end_ms"])
                                    continue
                                if msg_type == "playback_done":
                                    if int(data.get("generation_id", -1)) == active_audio_gen_id:
                                        playback_done_event.set()
                                    continue
                                if msg_type == "browser_timing":
                                    trace.mark(str(data.get("event", "browser_event"))[:64], ctx.turn_id, ctx.generation_id,
                                               browser_ms=data.get("browser_ms"))
                                    continue
                                if msg_type == "playback_started":
                                    evt_gen = int(data.get("generation_id", 0))
                                    if evt_gen == active_audio_gen_id and t_first_audio_sent_mono is not None:
                                        is_bot_speaking = True
                                        if smart_enabled and interaction_mode == "turn_taking":
                                            mic_reset_epoch += 1
                                            while not microphone_queue.empty():
                                                microphone_queue.get_nowait()
                                            while not audio_queue.empty():
                                                audio_queue.get_nowait()
                                            pre_connect_audio_buffer.clear()
                                        ctx.turn_phase = TurnPhase.BOT_SPEAKING
                                        last_browser_playback_ms = max(0.0, float(data.get("receive_to_playback_ms", 0)))
                                        trace.mark("browser_playback_started", ctx.turn_id, evt_gen,
                                                   browser_ms=data.get("browser_ms"), browser_delay_ms=last_browser_playback_ms)
                                        # Browser sends a duration, not an absolute timestamp from another clock.
                                        # This excludes server->browser transport; browser end-to-end is preferred.
                                        measured = data.get("speech_end_to_playback_ms")
                                        last_voice_to_voice_ms = max(0.0, float(measured)) if measured is not None else None
                                        complete_response_latency_ms = last_voice_to_voice_ms
                                        if first_turn_latency_ms is None:
                                            first_turn_latency_ms = last_voice_to_voice_ms
                                        metrics.record_browser_playback(last_browser_playback_ms)
                                        await push_state()
                                    continue
                                if msg_type == "config":
                                    first_config = not config_received
                                    config_received = True
                                    if first_config:
                                        initiation_mode="bot_first" if data.get("initiationMode")=="bot_first" else "user_first"
                                    sr = int(data.get("sampleRate", 16000))
                                    speech_rate = data.get("speechRate", speech_rate)
                                    ctx.voice_profile_id = data.get("voiceProfileId", ctx.voice_profile_id)
                                    background(
                                        _precache_static_phrases(campaign, ctx.voice_profile_id, speech_rate)
                                    )
                                    interaction_mode = data.get("interactionMode", interaction_mode)
                                    diagnostics_mode = bool(data.get("diagnosticsMode", diagnostics_mode))
                                    new_strict = bool(data.get("strictDeepgram", strict_deepgram))
                                    req_stt_prov = data.get("sttProvider", campaign.stt.provider)
                                    req_stt_model = data.get("sttModel", campaign.stt.model)
                                    req_ep_ms = max(100, min(3000, int(data.get("endpointingMs", current_endpointing_ms))))
                                    need_reinit = (
                                        first_config or req_stt_prov != requested_stt_provider
                                        or req_stt_model != requested_stt_model
                                        or sr != current_sample_rate
                                        or new_strict != strict_deepgram
                                        or req_ep_ms != current_endpointing_ms
                                    )
                                    strict_deepgram = new_strict
                                    current_endpointing_ms = req_ep_ms
                                    if need_reinit:
                                        bg_stt_init_task = background(_run_locked_stt_init(req_stt_prov, req_stt_model, sr, True))
                                    else:
                                        await push_state()
                                        maybe_start_introduction()
                                    continue
                                if msg_type == "control":
                                    if data.get("action") == "reset":
                                        ptt_pressed=False
                                        review_text="";review_revision+=1
                                        await send_json({"type":"speech_review","revision":review_revision,"text":""})
                                        mic_reset_epoch += 1
                                        mic_quality_reset_epoch += 1
                                        mic_calibration_epoch = 0
                                        smart_final_wait_until = 0.0
                                        while not microphone_queue.empty():
                                            microphone_queue.get_nowait()
                                        session_epoch += 1
                                        priority_stop_pending = False
                                        startup_ready_epoch=-1
                                        microphone_ready_epoch=-1
                                        if introduction_task and not introduction_task.done():
                                            introduction_task.cancel()
                                            await asyncio.gather(introduction_task,return_exceptions=True)
                                        introduction_in_progress=False
                                        pending_response_cancel_event.set()
                                        await cancel_bot_speech("session_reset")
                                        while not utterance_queue.empty():
                                            utterance_queue.get_nowait()
                                        while not audio_queue.empty():
                                            audio_queue.get_nowait()
                                        accumulated_words.clear()
                                        pre_connect_audio_buffer.clear()
                                        pending_utterance_epoch += 1
                                        pending_utterance_text = ""
                                        pending_utterance_segs = 0
                                        continuation_started_mono = 0.0
                                        continuation_window_status = "Idle"
                                        turn_completion_reason = "-"
                                        combined_segments_count = 0
                                        detected_incomplete_sentence = False
                                        response_cancellation_reason = "None"
                                        speech_activity_active = False
                                        last_interim_text = "-"
                                        last_accumulated_final_text = "-"
                                        first_turn_latency_ms = None
                                        last_voice_to_voice_ms = None
                                        complete_response_latency_ms = None
                                        last_spoken_preview = "-"
                                        pending_response_cancel_event.clear()
                                        if silence_timer_task:
                                            silence_timer_task.cancel()
                                        if continuation_timer_task:
                                            continuation_timer_task.cancel()
                                        if dg_client and dg_client.connected:
                                            dg_client.reset_turn_buffers()
                                        elif requested_stt_provider == "deepgram":
                                            bg_stt_init_task = background(_run_locked_stt_init(
                                                requested_stt_provider, requested_stt_model, current_sample_rate, True))
                                        else:
                                            stt_session.reset()
                                        ctx_new = SessionContext(
                                            client_id=client_id,
                                            campaign_snapshot=campaign,
                                            voice_profile_id=ctx.voice_profile_id,
                                        )
                                        ctx_new.generation_id = ctx.generation_id
                                        ctx_new.turn_id = ctx.turn_id
                                        ctx.__dict__.update(ctx_new.__dict__)
                                        engine.start_session(ctx, campaign, user_first=True)
                                        await push_state()
                                        await send_json({"type": "ctrl", "action": "listening"})
                                        continue
                                    if data.get("speechRate"):
                                        speech_rate = data["speechRate"]
                                    if data.get("voiceProfileId"):
                                        ctx.voice_profile_id = data["voiceProfileId"]
                                    if data.get("speechRate") or data.get("voiceProfileId"):
                                        background(
                                            _precache_static_phrases(campaign, ctx.voice_profile_id, speech_rate)
                                        )
                                    if data.get("interactionMode"):
                                        interaction_mode = data["interactionMode"]
                                    if "diagnosticsMode" in data:
                                        diagnostics_mode = bool(data["diagnosticsMode"])
                                    strict_changed = False
                                    if "strictDeepgram" in data:
                                        new_strict = bool(data["strictDeepgram"])
                                        strict_changed = new_strict != strict_deepgram
                                        strict_deepgram = new_strict
                                    ep_changed = False
                                    if "endpointingMs" in data:
                                        new_ep = max(100, min(3000, int(data["endpointingMs"])))
                                        ep_changed = new_ep != current_endpointing_ms
                                        current_endpointing_ms = new_ep
                                    if data.get("sttProvider") or data.get("sttModel") or strict_changed or ep_changed:
                                        bg_stt_init_task = background(_run_locked_stt_init(
                                            data.get("sttProvider", requested_stt_provider),
                                            data.get("sttModel", requested_stt_model), current_sample_rate, True))
                                    else:
                                        await push_state()
                                    continue
                        except json.JSONDecodeError:
                            pass

                        if raw.strip():
                            stopping = is_immediate_stop_or_optout(raw)
                            cancel_needed = is_bot_speaking or active_audio_dispatched or pending_response_generating or introduction_in_progress
                            if stopping:
                                priority_stop_pending = True
                                priority_stop_revision += 1
                                if initiation_mode == "bot_first":
                                    introduction_epoch = session_epoch  # Never relaunch after stop.
                                if introduction_task and not introduction_task.done():
                                    introduction_task.cancel()
                                    await asyncio.gather(introduction_task, return_exceptions=True)
                                introduction_in_progress = False
                                for timer in (continuation_timer_task, silence_timer_task):
                                    if timer and not timer.done(): timer.cancel()
                                pending_utterance_text = ""
                                pending_utterance_segs = 0
                                while not utterance_queue.empty(): utterance_queue.get_nowait()
                            elif priority_stop_pending:
                                continue
                            if initiation_mode=="bot_first" and introduction_epoch!=session_epoch and not is_immediate_stop_or_optout(raw):
                                await send_json({"type":"error","message":"The microphone and playback are still preparing for Lisa's introduction."})
                                continue
                            if cancel_needed:
                                await cancel_bot_speech("text_barge_in")
                            await utterance_queue.put((raw.strip(), False, time.perf_counter(), 1, "text_input"))
                        continue

                    if message.kind == "audio":
                        packets_rx += 1
                        chunk = message.audio
                        captured_ms = incoming_capture_ms
                        incoming_capture_ms = None
                        valid, err = validate_pcm16_chunk(chunk, current_sample_rate)
                        if not valid:
                            last_error = err
                            logger.debug("Invalid audio chunk ignored: %s", err)
                            continue
                        if mic_muted:
                            continue
                        if smart_enabled:
                            if current_sample_rate != 16000:
                                await send_json({"type":"error", "message":"Smart Microphone requires mono 16 kHz PCM16."})
                                continue
                            if microphone_queue.full():
                                microphone_queue.get_nowait()
                                audio_dropped += 1
                                mic_reset_epoch += 1
                                last_error = "Local microphone processor backlog; discontinuity reset"
                            microphone_queue.put_nowait((chunk, time.monotonic(), captured_ms, mic_reset_epoch, ptt_pressed))
                            continue
                        if not first_meaningful_audio and compute_rms(chunk) >= campaign.stt.vad_rms_threshold:
                            first_meaningful_audio = True
                            trace.mark("first_meaningful_audio_received", ctx.turn_id, ctx.generation_id)
                        if compute_rms(chunk) >= campaign.stt.vad_rms_threshold:
                            ctx.touch()

                        # In turn_taking mode, suppress mic ONLY after audio playback has actually dispatched
                        # (never during pre-audio response generation or continuation wait!)
                        if interaction_mode == "turn_taking" and (
                            is_bot_speaking or time.monotonic() < echo_guard_until
                        ):
                            continue

                        input_rms = compute_rms(chunk)
                        if input_rms >= max(campaign.stt.vad_rms_threshold, campaign.stt.barge_in_rms_threshold):
                            last_input_voice_mono = time.monotonic()
                            pending_voice_chunks += 1
                            if pending_response_generating and not is_bot_speaking and pending_voice_chunks >= 2:
                                speech_activity_active = True
                                response_cancellation_reason = "continued_pcm_before_playback"
                                pending_response_cancel_event.set()
                                if engine_task and not engine_task.done():
                                    engine_task.cancel()
                                if active_speak_task and not active_speak_task.done():
                                    active_speak_task.cancel()
                                if active_audio_dispatched:
                                    await send_json({"type":"ctrl", "action":"stop_playback", "generation_id":ctx.next_generation()})
                        else:
                            pending_voice_chunks = 0

                        # Buffer mic audio during initial Deepgram handshake; block audio on strict failure
                        if active_stt_provider == "connecting":
                            if len(pre_connect_audio_buffer) == pre_connect_audio_buffer.maxlen:
                                audio_dropped += 1
                                last_error = "Startup audio buffer full; oldest chunk dropped"
                            pre_connect_audio_buffer.append((chunk, time.monotonic(), captured_ms))
                            continue
                        if active_stt_provider == "none":
                            continue

                        # If Deepgram streaming is active, forward PCM16 audio directly
                        if active_stt_provider == "deepgram" and dg_client and dg_client.connected:
                            if audio_queue.full():
                                audio_queue.get_nowait()
                                audio_dropped += 1
                                last_error = "Audio queue overflow; oldest chunk dropped"
                            audio_queue.put_nowait((chunk, time.monotonic(), captured_ms))
                            continue

                        res = stt_session.process_chunk(chunk)
                        last_stt_latency_ms = res.latency_ms
                        if res.utterance_duration_ms:
                            last_utterance_duration_ms = res.utterance_duration_ms
                        metrics.record_stt(res.latency_ms)

                        # Full-duplex genuine barge-in: require sustained speech (2+ chunks)
                        if interaction_mode == "full_duplex" and is_bot_speaking and active_audio_dispatched:
                            if (
                                res.rms >= campaign.stt.barge_in_rms_threshold
                                and len(res.partial or res.text) >= campaign.stt.barge_in_min_chars
                            ):
                                sustained_barge_chunks += 1
                                if sustained_barge_chunks >= 2:
                                    sustained_barge_chunks = 0
                                    await cancel_bot_speech("voice_barge_in")
                            else:
                                sustained_barge_chunks = 0
                            continue

                        if res.partial:
                            speech_activity_active = True
                            last_interim_text = res.partial
                            ctx.turn_phase = TurnPhase.USER_SPEAKING
                            if (
                                pending_response_generating
                                and not is_bot_speaking
                                and len(res.partial.strip()) >= campaign.stt.barge_in_min_chars
                            ):
                                response_cancellation_reason = "user_continued_speaking"
                                pending_response_cancel_event.set()
                                if active_speak_task and not active_speak_task.done():
                                    active_speak_task.cancel()
                            if continuation_timer_task and not continuation_timer_task.done():
                                continuation_timer_task.cancel()
                                continuation_window_status = "Extending (Speech Active)"
                                _schedule_continuation_timer(900)
                            await send_json(
                                {
                                    "type": "stt",
                                    "partial": res.partial,
                                    "vad": res.speech_detected,
                                    "rms": round(res.rms, 1),
                                    "packets_rx": packets_rx,
                                }
                            )

                        if res.is_final and res.meaningful:
                            speech_activity_active = False
                            last_interim_text = "-"
                            last_stt_conf = res.confidence
                            ctx.turn_phase = TurnPhase.FINALIZING_TRANSCRIPT
                            accumulated_words.append(res.text)
                            await send_json(
                                {
                                    "type": "stt",
                                    "final": " ".join(accumulated_words),
                                    "confidence": round(res.confidence, 2),
                                    "vad": res.speech_detected,
                                    "rms": round(res.rms, 1),
                                    "packets_rx": packets_rx,
                                }
                            )
                            if silence_timer_task:
                                silence_timer_task.cancel()
                            combined = " ".join(accumulated_words).strip().lower()
                            timeout_ms = (
                                campaign.stt.quick_word_timeout_ms
                                if combined in _QUICK_WORDS
                                else campaign.stt.silence_timeout_ms
                            )
                            silence_timer_task = asyncio.create_task(flush_silence(timeout_ms / 1000.0))
            except TransportClosed:
                disconnected_cleanly = True
                await utterance_queue.put(None)
            except Exception as exc:
                metrics.record_error()
                last_error = str(exc)
                if campaign.natural_demo:
                    demo_end_reason = 'receiver_error'
                logger.error("Receiver error for %s: %s", client_id, exc)
                await utterance_queue.put(None)

        async def microphone_worker():
            nonlocal introduction_epoch, introduction_in_progress
            nonlocal microphone_ready_epoch
            nonlocal smart_final_wait_until, smart_last_gate_end
            nonlocal smart_snapshot, last_input_voice_mono, speech_activity_active, last_error
            nonlocal response_cancellation_reason, continuation_started_mono, audio_dropped
            microphone = None
            seen_epoch = -1
            seen_calibration_epoch = 0
            seen_quality_reset_epoch = 0
            last_telemetry = 0.0
            while True:
                try:
                    chunk, received, browser_ms, queued_epoch, frame_ptt = await asyncio.wait_for(microphone_queue.get(), .25)
                except asyncio.TimeoutError:
                    if microphone is None or not smart_enabled:
                        continue
                    # Let the same ordered action path finalize accepted speech if capture stalls.
                    chunk, received, browser_ms, queued_epoch, frame_ptt = b'', time.monotonic(), None, mic_reset_epoch, ptt_pressed
                if queued_epoch != mic_reset_epoch or not smart_enabled:
                    continue
                try:
                    if microphone is None:
                        microphone = await asyncio.to_thread(SmartMicrophone, smart_settings)
                    if seen_epoch != mic_reset_epoch:
                        microphone.settings = smart_settings
                        microphone.reset()
                        seen_epoch = mic_reset_epoch
                    if seen_quality_reset_epoch != mic_quality_reset_epoch:
                        microphone.clear_quality()
                        seen_quality_reset_epoch = mic_quality_reset_epoch
                    if seen_calibration_epoch != mic_calibration_epoch:
                        if mic_calibration_epoch and smart_settings.pipeline not in {"phase9", "browser", "quiet_speech"}:
                            microphone.start_calibration()
                        seen_calibration_epoch = mic_calibration_epoch
                    microphone.settings = smart_settings
                    echo_block = interaction_mode == "turn_taking" and (is_bot_speaking or time.monotonic() < echo_guard_until)
                    startup_block = not caller_only_audio and initiation_mode=="bot_first" and (introduction_epoch!=session_epoch or (introduction_in_progress and (interaction_mode=="turn_taking" or not active_audio_dispatched)))
                    actions = await asyncio.to_thread(microphone.process, chunk, received, browser_ms,
                        blocked=mic_muted or echo_block or startup_block, ptt_pressed=frame_ptt, playback=is_bot_speaking)
                    if queued_epoch != mic_reset_epoch:
                        continue
                    smart_snapshot = microphone.snapshot()
                    smart_snapshot["provider_audio_bytes_sent"] = getattr(dg_client, "audio_bytes_sent", 0)
                    microphone_ready_epoch=session_epoch
                    maybe_start_introduction()
                    if microphone.open and microphone.probability >= smart_settings.end_threshold:
                        last_input_voice_mono = microphone.last_voiced_mono or received
                        ctx.touch()
                        speech_activity_active = True
                        ctx.turn_phase = TurnPhase.USER_SPEAKING
                        if pending_response_generating and not is_bot_speaking and not priority_stop_pending:
                            response_cancellation_reason = "neural_speech_before_playback"
                            pending_response_cancel_event.set()
                            if engine_task and not engine_task.done():
                                engine_task.cancel()
                            if active_speak_task and not active_speak_task.done():
                                active_speak_task.cancel()
                            if active_audio_dispatched:
                                await send_json({"type":"ctrl", "action":"stop_playback", "generation_id":ctx.next_generation()})
                    elif microphone.state.value in {"FINALIZING", "WAITING_FOR_SPEECH", "GATE_CLOSED"}:
                        speech_activity_active = False
                    for action in actions:
                        if action.kind == "start":
                            trace.mark("neural_speech_onset", ctx.turn_id, ctx.generation_id, utterance_id=action.utterance_id, gate_epoch=action.epoch)
                            interrupt_intro = caller_only_audio and introduction_in_progress
                            if caller_only_audio and not priority_stop_pending:
                                introduction_epoch = session_epoch
                                if introduction_task and not introduction_task.done():
                                    introduction_task.cancel()
                                    await asyncio.gather(introduction_task, return_exceptions=True)
                                    introduction_in_progress = False
                            if not priority_stop_pending and (is_bot_speaking or interrupt_intro or (caller_only_audio and active_audio_dispatched)) and interaction_mode == "full_duplex":
                                await cancel_bot_speech("neural_full_duplex_speech")
                        elif action.kind in {"audio", "end"}:
                            packet = (action.pcm if action.kind == "audio" else None, action.received_mono, action.browser_end_ms)
                            if action.kind == "end":
                                smart_last_gate_end = action.received_mono or time.monotonic()
                                smart_final_wait_until = time.monotonic() + 2.0
                                trace.mark("local_gate_closed", ctx.turn_id, ctx.generation_id,
                                           utterance_id=action.utterance_id, gate_epoch=action.epoch)
                                speech_activity_active = False
                                ctx.turn_phase = TurnPhase.FINALIZING_TRANSCRIPT
                            if active_stt_provider == "connecting":
                                if len(pre_connect_audio_buffer) == pre_connect_audio_buffer.maxlen:
                                    audio_dropped += 1
                                    trace.mark("smart_reconnect_buffer_overflow", ctx.turn_id, ctx.generation_id)
                                pre_connect_audio_buffer.append(packet)
                            elif active_stt_provider == "deepgram":
                                await audio_queue.put(packet)
                            elif active_stt_provider == "vosk":
                                result = stt_session.process_chunk(action.pcm) if action.kind == "audio" else stt_session.flush_final()
                                if result.is_final and result.meaningful:
                                    await handle_dg_result(result)
                    if actions or time.monotonic()-last_telemetry >= .2:
                        last_telemetry = time.monotonic()
                        await send_json({"type":"smart_mic", **smart_snapshot, "muted":mic_muted, "echo_blocked":echo_block})
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # Fail closed: a missing neural runtime must never turn into RMS-only cloud forwarding.
                    last_error = f"Smart Microphone unavailable: {exc}"
                    await send_json({"type":"error", "message":last_error})
                    smart_snapshot = {"gate_state":"GATE_CLOSED", "error":last_error}
                    await asyncio.sleep(.25)

        async def audio_sender():
            while True:
                chunk, received, browser_ms = await audio_queue.get()
                age = elapsed_ms(received)
                if chunk is not None and age > 2000:
                    trace.mark("audio_queue_expired", ctx.turn_id, ctx.generation_id, queue_age_ms=age)
                    continue
                if dg_client and dg_client.connected:
                    trace.mark("audio_forwarded", ctx.turn_id, ctx.generation_id, queue_age_ms=age, queue_size=audio_queue.qsize())
                    if chunk is None:
                        await bounded_finalize()
                        trace.mark("stt_finalize_requested", ctx.turn_id, ctx.generation_id)
                    else:
                        await dg_client.send_audio(chunk, received, browser_ms)

        microphone_task = asyncio.create_task(microphone_worker())
        audio_sender_task = asyncio.create_task(audio_sender())
        receiver_task = asyncio.create_task(receiver())
        inactivity_task = asyncio.create_task(inactivity_watcher())

        try:
            while True:
                item = await utterance_queue.get()
                if item is None:
                    break
                utterance, from_voice, t_eos, seg_count, comp_reason = item
                if priority_stop_pending and not is_immediate_stop_or_optout(utterance):
                    continue
                ctx.silence_count = 0

                if diagnostics_mode:
                    ctx.next_turn()
                    last_raw_transcript = utterance
                    await send_json({"type": "transcript", "speaker": "user", "text": utterance})
                    ctx.turn_phase = TurnPhase.WAITING_FOR_USER
                    await push_state()
                    await send_json({"type": "ctrl", "action": "listening"})
                    continue

                transaction_epoch = session_epoch
                turn_stop_revision = priority_stop_revision
                ctx_snap = _snapshot_ctx(ctx)
                active_speech_end = last_speech_end if from_voice else None
                active_browser_speech_end = last_browser_speech_end if from_voice else None
                trace.mark("response_generation_started", ctx.turn_id, ctx.generation_id)
                pending_response_generating = True
                pending_response_cancel_event.clear()
                in_flight_utterance = utterance
                in_flight_segs = seg_count

                ctx.next_turn()
                ctx.turn_phase = TurnPhase.PROCESSING
                combined_segments_count = seg_count
                turn_completion_reason = comp_reason
                await send_json({"type": "ctrl", "action": "processing"})

                ctx.turn_phase = TurnPhase.GENERATING_RESPONSE
                last_turn_from_voice = from_voice
                if not from_voice:
                    last_endpointing_latency_ms = 0.0
                    last_stt_finalization_ms = 0.0
                t0 = time.perf_counter()
                engine_task = asyncio.create_task(
                    engine.clarify_uncertain(ctx) if campaign.internal_telephone_demo and comp_reason == "unreliable_input"
                    else engine.handle_turn(ctx, utterance))
                try:
                    turn = await engine_task
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise  # Session shutdown is not an ordinary barge-in.
                    turn = None
                trace.mark("response_generation_completed", ctx.turn_id, ctx.generation_id)
                if transaction_epoch != session_epoch:
                    pending_response_generating = False
                    continue
                turn_ms = (time.perf_counter() - t0) * 1000.0

                # If caller continued speaking while NLU/LLM ran, cancel & recombine cleanly!
                if turn is None or (from_voice and pending_response_cancel_event.is_set()):
                    rollback_pending(ctx_snap)
                    pending_response_generating = False
                    if priority_stop_pending:
                        continue  # A cancelled prior turn must not overtake the queued stop.
                    pending_response_cancel_event.clear()
                    merged = merge_transcript_segments(in_flight_utterance, pending_utterance_text)
                    pending_utterance_text = ""
                    pending_utterance_segs = 0
                    if speech_activity_active:
                        pending_utterance_text = merged
                        pending_utterance_segs = in_flight_segs
                        ctx.turn_phase = TurnPhase.FINALIZING_TRANSCRIPT
                        _schedule_continuation_timer(1600)
                    else:
                        await _accept_finalized_segment(merged, last_stt_conf or 1.0, in_flight_segs, True, t_eos)
                    continue

                last_llm_latency_ms = turn.llm_latency_ms
                last_engine_latency_ms = max(0.01, turn_ms - turn.llm_latency_ms)
                last_response_mode = turn.response_mode
                last_intent = turn.detected_intent.value
                last_raw_transcript = turn.raw_transcript or utterance
                last_interpreted_candidate = turn.interpreted_candidate or "-"
                last_contextual_correction = turn.contextual_correction_applied
                last_confirmation_required = turn.confirmation_required

                clean_bot_text = sanitize_for_tts(turn.response_text)
                last_spoken_preview = format_for_tts(clean_bot_text)

                if not from_voice and comp_reason != "unreliable_input":
                    # Emit user transcript immediately for text turns
                    await send_json({"type": "transcript", "speaker": "user", "text": utterance})

                terminal_generation = ctx.generation_id + 1
                if caller_only_audio and turn.signal in {"[DROP]", "[TRANSFER]"}:
                    await send_json({"type":"terminal_response", "phase":"prepared",
                                     "generation_id":terminal_generation, "signal":turn.signal})
                # Synthesize first chunk & speak; if voice user continued before audio dispatched, abort & merge!
                spoke = await start_speaking(
                    turn.response_text,
                    t_eos,
                    from_voice,
                    clean_bot_text,
                    turn_ms,
                    utterance,
                )
                pending_response_generating = False
                if caller_only_audio and turn.signal in {"[DROP]", "[TRANSFER]"}:
                    await send_json({"type":"terminal_response", "phase":"completed" if spoke else "not_completed",
                                     "generation_id":terminal_generation, "signal":turn.signal})
                if transaction_epoch != session_epoch:
                    continue

                if from_voice and not spoke and pending_response_cancel_event.is_set():
                    rollback_pending(ctx_snap)
                    if priority_stop_pending:
                        continue
                    pending_response_cancel_event.clear()
                    merged = merge_transcript_segments(in_flight_utterance, pending_utterance_text)
                    pending_utterance_text = ""
                    pending_utterance_segs = 0
                    if speech_activity_active:
                        pending_utterance_text = merged
                        pending_utterance_segs = in_flight_segs
                        ctx.turn_phase = TurnPhase.FINALIZING_TRANSCRIPT
                        _schedule_continuation_timer(1600)
                    else:
                        await _accept_finalized_segment(merged, last_stt_conf or 1.0, in_flight_segs, True, t_eos)
                    continue

                if turn.used_llm:
                    metrics.record_llm(turn.llm_latency_ms or turn_ms)
                if turn.dnc_suppressed:
                    metrics.record_dnc()

                if turn.signal in {"[TRANSFER]", "[DROP]"}:
                    if caller_only_audio and not spoke:
                        if turn.signal == "[DROP]" and priority_stop_revision > turn_stop_revision:
                            continue  # A newer explicit stop (e.g. DNC) owns the final acknowledgment.
                        break  # No terminal delivery / handoff claim without completed playout.
                    await send_json(
                        {
                            "type": "meta",
                            "signal": turn.signal,
                            "final_outcome": turn.final_outcome.value if turn.final_outcome else None,
                        }
                    )
                    if services.terminal_handler is not None:
                        if await services.terminal_handler(turn.signal):
                            continue  # A queued withdrawal owns its terminal acknowledgment.
                    else:
                        await asyncio.sleep(0.5)
                    break
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            metrics.record_error()
            logger.error("Session loop error for %s: %s", client_id, exc)
            await send_json({"type": "error", "message": "A technical issue occurred. Ending session."})
        finally:
            with anyio.CancelScope(shield=True):
                session_epoch += 1
                connection_epoch += 1
                receiver_task.cancel()
                audio_sender_task.cancel()
                microphone_task.cancel()
                inactivity_task.cancel()
                for task in list(background_tasks):
                    task.cancel()
                await asyncio.gather(receiver_task, audio_sender_task, microphone_task, inactivity_task, *background_tasks, return_exceptions=True)
                if bg_stt_init_task and not bg_stt_init_task.done():
                    bg_stt_init_task.cancel()
                if dg_client:
                    await dg_client.close()
                if silence_timer_task:
                    silence_timer_task.cancel()
                if continuation_timer_task:
                    continuation_timer_task.cancel()
                if active_speak_task and not active_speak_task.done():
                    active_speak_task.cancel()
                metrics.session_ended(disconnected=not disconnected_cleanly)
                try:
                    await transport.close()
                except Exception:
                    pass
                if campaign.natural_demo:
                    reason = demo_end_reason if demo_end_reason != 'not_observed' else (
                        'conversation_terminal' if ctx.final_outcome else
                        'transport_closed' if disconnected_cleanly else 'session_cancelled_or_error')
                    logger.info('Demo ended: reason=%s outcome=%s', reason, ctx.final_outcome)
                else:
                    logger.info("Client #%s ended (outcome=%s)", client_id, ctx.final_outcome)

