"""Speech-to-Text providers: Deepgram Streaming (Nova-3 / Flux), Vosk (offline), and optional Faster-Whisper."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional
from urllib.parse import urlencode

import numpy as np
import websockets
from vosk import KaldiRecognizer, Model
from websockets.exceptions import InvalidStatus

from .config import STTConfig
from .turn_completion import merge_transcript_segments

logger = logging.getLogger(__name__)

_PHONETIC_CORRECTIONS = [
    (r"\bsick tea\b", "sixty"),
    (r"\bsick steep\b", "sixty"),
    (r"\bsick t\b", "sixty"),
    (r"\bfor tea\b", "forty"),
    (r"\bfor t\b", "forty"),
    (r"\bfif tea\b", "fifty"),
    (r"\bfif t\b", "fifty"),
    (r"\bthir tea\b", "thirty"),
    (r"\bthir t\b", "thirty"),
    (r"\bsev entire\b", "seventy"),
    (r"\bsev in tea\b", "seventy"),
    (r"\bsev inti\b", "seventy"),
    (r"\baid tea\b", "eighty"),
    (r"\bate tea\b", "eighty"),
    (r"\bnine tea\b", "ninety"),
    (r"\bya\b", "yeah"),
    (r"\byah\b", "yeah"),
    (r"\bnah\b", "no"),
    (r"\byeah sure\b", "yes"),
    (r"\bhow low\b", "hello"),
    (r"\bhallow\b", "hello"),
    (r"\bgood buy\b", "goodbye"),
    (r"\bthanks you\b", "thank you"),
]
_COMPILED_CORRECTIONS = [(re.compile(p, re.I), r) for p, r in _PHONETIC_CORRECTIONS]

_NOISE_TOKENS = {"uh", "um", "hmm", "hm", "ah", "eh", "huh", "the"}

MEDICARE_KEYTERMS = [
    "Medicare",
    "Part A",
    "Part B",
    "Both",
    "Neither",
    "Hospital coverage",
    "Medical coverage",
    "Medicare card",
]


def local_correct_stt(raw_text: str) -> str:
    """Instant phonetic correction for common number/greeting artifacts."""
    corrected = raw_text
    for pattern, replacement in _COMPILED_CORRECTIONS:
        corrected = pattern.sub(replacement, corrected)
    return corrected.strip()


def validate_pcm16_chunk(data: bytes, sample_rate: int = 16000) -> tuple[bool, str]:
    """Validate incoming raw PCM16 mono audio bytes."""
    if not data:
        return False, "Empty audio chunk"
    if len(data) % 2 != 0:
        return False, "PCM16 chunk byte length must be even"
    if not (8000 <= sample_rate <= 48000):
        return False, f"Unsupported sample rate: {sample_rate}"
    return True, ""


def compute_rms(pcm16_bytes: bytes) -> float:
    """Compute root-mean-square amplitude of PCM16 audio chunk."""
    if len(pcm16_bytes) < 2:
        return 0.0
    samples = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples * samples)))


@dataclass
class STTResult:
    """Structured transcription result from an audio chunk."""

    text: str = ""
    partial: str = ""
    is_final: bool = False
    speech_final: bool = False
    confidence: float = 1.0
    rms: float = 0.0
    speech_detected: bool = False
    meaningful: bool = False
    is_duplicate: bool = False
    latency_ms: float = 0.0
    endpointing_latency_ms: float = 0.0
    finalization_latency_ms: float = 0.0
    utterance_duration_ms: float = 0.0
    provider_used: str = "vosk"
    model_used: str = ""
    segment_id: int = 0
    turn_id: int = 0
    combined_segments: int = 1
    epoch: int = 0
    speech_start_mono: Optional[float] = None
    speech_end_mono: Optional[float] = None
    audio_end_seconds: Optional[float] = None
    browser_speech_end_ms: Optional[float] = None


class STTSession(ABC):
    """Per-session speech recognition interface."""

    @abstractmethod
    def process_chunk(self, pcm16_bytes: bytes) -> STTResult:
        """Feed PCM16 audio synchronously (used by Vosk & tests)."""

    @abstractmethod
    def reset(self) -> None:
        """Reset recognizer buffers (e.g., after barge-in or bot playback)."""

    @abstractmethod
    def flush_final(self) -> STTResult:
        """Flush any remaining buffered audio as final."""


class VoskSTTSession(STTSession):
    """Per-session Vosk recognizer with pre-roll ring buffer, VAD, confidence, and dedupe."""

    def __init__(
        self,
        model: Optional[Model],
        sample_rate: int,
        config: STTConfig,
        model_name: str = "vosk-model-small-en-us-0.15",
    ) -> None:
        self._sample_rate = sample_rate
        self._config = config
        self._model_name = model_name
        self._recognizer: Optional[KaldiRecognizer] = None
        if model is not None:
            self._recognizer = KaldiRecognizer(model, sample_rate)
            self._recognizer.SetWords(True)

        self._noise_floor: float = 75.0
        self._recent_finals: deque[tuple[str, float]] = deque(maxlen=6)
        self._buffer_bytes = bytearray()
        self._max_buffer_bytes = sample_rate * 2 * 10  # Bound to 10s PCM16

        # Pre-roll buffer (~300ms) so first syllable of "Both" / "Part A" is never lost
        pre_roll_bytes = int(sample_rate * 2 * (config.pre_roll_ms / 1000.0))
        self._pre_roll: deque[bytes] = deque()
        self._pre_roll_max_bytes = max(4000, pre_roll_bytes)
        self._pre_roll_bytes_len = 0
        self._in_speech = False
        self._speech_start_ts: Optional[float] = None

    def reset(self) -> None:
        if self._recognizer is not None:
            self._recognizer.Reset()
        self._buffer_bytes.clear()
        self._pre_roll.clear()
        self._pre_roll_bytes_len = 0
        self._in_speech = False
        self._speech_start_ts = None

    def _push_pre_roll(self, chunk: bytes) -> None:
        self._pre_roll.append(chunk)
        self._pre_roll_bytes_len += len(chunk)
        while self._pre_roll_bytes_len > self._pre_roll_max_bytes and len(self._pre_roll) > 1:
            removed = self._pre_roll.popleft()
            self._pre_roll_bytes_len -= len(removed)

    def process_chunk(self, pcm16_bytes: bytes) -> STTResult:
        t0 = time.perf_counter()
        rms = compute_rms(pcm16_bytes)

        effective_threshold = max(self._config.vad_rms_threshold, self._noise_floor * 1.75)
        speech_detected = rms >= effective_threshold
        if not speech_detected and rms > 0:
            self._noise_floor = 0.92 * self._noise_floor + 0.08 * rms

        # Maintain bounded per-session rolling audio buffer
        self._buffer_bytes.extend(pcm16_bytes)
        if len(self._buffer_bytes) > self._max_buffer_bytes:
            del self._buffer_bytes[: len(self._buffer_bytes) - self._max_buffer_bytes]

        if self._recognizer is None:
            return STTResult(
                rms=rms,
                speech_detected=speech_detected,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                provider_used="vosk",
                model_used="unavailable",
            )

        # Feed pre-roll audio on speech onset so first syllable is preserved
        if speech_detected and not self._in_speech:
            self._in_speech = True
            self._speech_start_ts = time.monotonic()
            while self._pre_roll:
                self._recognizer.AcceptWaveform(self._pre_roll.popleft())
            self._pre_roll_bytes_len = 0
        elif not speech_detected and not self._in_speech:
            self._push_pre_roll(pcm16_bytes)

        if self._recognizer.AcceptWaveform(pcm16_bytes):
            raw = json.loads(self._recognizer.Result())
            text = local_correct_stt(raw.get("text", ""))
            conf = self._extract_confidence(raw)
            meaningful = self._is_meaningful(text, conf)
            is_dup = self._is_duplicate(text)
            dur_ms = (
                (time.monotonic() - self._speech_start_ts) * 1000.0
                if self._speech_start_ts
                else 0.0
            )
            self._in_speech = False
            self._speech_start_ts = None
            if meaningful and not is_dup:
                self._recent_finals.append((text.lower(), time.monotonic()))
            return STTResult(
                text=text,
                is_final=True,
                speech_final=True,
                confidence=conf,
                rms=rms,
                speech_detected=speech_detected,
                meaningful=meaningful and not is_dup,
                is_duplicate=is_dup,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                utterance_duration_ms=dur_ms,
                provider_used="vosk",
                model_used=self._model_name,
            )

        partial_raw = json.loads(self._recognizer.PartialResult())
        partial_text = local_correct_stt(partial_raw.get("partial", ""))
        return STTResult(
            partial=partial_text,
            is_final=False,
            rms=rms,
            speech_detected=speech_detected or bool(partial_text),
            meaningful=self._is_meaningful(partial_text, 1.0),
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            provider_used="vosk",
            model_used=self._model_name,
        )

    def flush_final(self) -> STTResult:
        if self._recognizer is None:
            return STTResult(is_final=True, provider_used="vosk", model_used="unavailable")
        raw = json.loads(self._recognizer.FinalResult())
        text = local_correct_stt(raw.get("text", ""))
        conf = self._extract_confidence(raw)
        meaningful = self._is_meaningful(text, conf)
        self._in_speech = False
        self._speech_start_ts = None
        return STTResult(
            text=text,
            is_final=True,
            speech_final=True,
            confidence=conf,
            meaningful=meaningful,
            provider_used="vosk",
            model_used=self._model_name,
        )

    def _extract_confidence(self, vosk_result: dict) -> float:
        words = vosk_result.get("result")
        if not words or not isinstance(words, list):
            return 1.0 if vosk_result.get("text") else 0.0
        confs = [float(w.get("conf", 1.0)) for w in words if isinstance(w, dict)]
        return sum(confs) / len(confs) if confs else 0.0

    def _is_meaningful(self, text: str, confidence: float) -> bool:
        if not text or len(text.strip()) < 2:
            return False
        if confidence < self._config.min_confidence:
            return False
        tokens = text.lower().split()
        if len(tokens) == 1 and tokens[0] in _NOISE_TOKENS:
            return False
        return True

    def _is_duplicate(self, text: str) -> bool:
        if not text:
            return False
        now = time.monotonic()
        low = text.lower()
        for prev_text, prev_ts in self._recent_finals:
            if prev_text == low and (now - prev_ts) < 1.2:
                return True
        return False


_DEEPGRAM_FILLER_TOKENS = {"uh", "um", "hmm", "hm", "ah", "eh", "huh"}


@dataclass
class DeepgramHandshakeDiagnostics:
    """Sanitized Deepgram WebSocket connection & HTTP rejection diagnostics."""

    connected: bool = False
    http_status: Optional[int] = None
    request_id: str = ""
    err_code: str = ""
    err_msg: str = ""
    response_body: str = ""
    sanitized_url: str = ""
    model: str = ""
    auth_header_format: str = "Authorization: Token <REDACTED>"

    def format_error(self) -> str:
        if self.http_status is not None:
            parts = [f"HTTP {self.http_status}"]
            if self.err_code:
                parts.append(self.err_code)
            if self.request_id:
                parts.append(f"[request_id={self.request_id}]")
            detail = self.err_msg or self.response_body or "WebSocket handshake rejected"
            return f"Deepgram handshake rejected ({' '.join(parts)}): {detail}"
        if self.err_msg:
            return f"Deepgram connection failed: {self.err_msg}"
        return "Deepgram connection failed"


def extract_deepgram_diagnostics(
    exc: Exception,
    sanitized_url: str,
    model: str,
) -> DeepgramHandshakeDiagnostics:
    """Extract HTTP status, Deepgram request ID, error code, and body without exposing secrets."""
    diag = DeepgramHandshakeDiagnostics(
        connected=False,
        sanitized_url=sanitized_url,
        model=model,
    )
    if isinstance(exc, InvalidStatus):
        resp = exc.response
        diag.http_status = resp.status_code
        body_text = ""
        if getattr(resp, "body", None):
            body_text = resp.body.decode("utf-8", errors="replace").strip()
        parsed: dict = {}
        if body_text:
            try:
                parsed = json.loads(body_text)
            except Exception:
                parsed = {}
        headers = getattr(resp, "headers", None)
        header_req_id = headers.get("dg-request-id", "") if headers else ""
        diag.request_id = header_req_id or str(parsed.get("request_id", ""))
        diag.err_code = str(parsed.get("err_code", ""))
        diag.err_msg = str(parsed.get("err_msg", ""))
        diag.response_body = body_text[:400]
    else:
        diag.err_msg = f"{type(exc).__name__}: {exc}"
    return diag


def _is_meaningful_deepgram_text(text: str, conf: float, min_conf: float) -> bool:
    cleaned = re.sub(r"[^\w\s]", "", (text or "")).strip().lower()
    if not cleaned:
        return False
    if conf < min_conf:
        return False
    tokens = cleaned.split()
    if len(tokens) == 1 and tokens[0] in _DEEPGRAM_FILLER_TOKENS:
        return False
    if len(cleaned) == 1 and cleaned not in {"a", "b"}:
        return False
    return True


class _BaseDeepgramClient(ABC):
    """Shared WebSocket lifecycle & diagnostics base for Deepgram STT clients."""

    def __init__(
        self,
        api_key: str,
        config: STTConfig,
        on_result: Callable[[STTResult], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._config = config
        self._on_result = on_result
        self._on_error = on_error
        self._ws = None
        self._recv_task: Optional[asyncio.Task] = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self.connected = False
        self.last_diagnostics = DeepgramHandshakeDiagnostics(
            sanitized_url=self.build_url(),
            model=self._config.model,
        )
        self._recent_finals: deque[tuple[str, float]] = deque(maxlen=8)
        self._last_send_ts = time.monotonic()
        self._last_voiced_send_ts = time.monotonic()
        self._speech_onset_ts: Optional[float] = None
        self._audio_seconds = 0.0
        self.audio_bytes_sent = 0
        self._audio_clock: deque[tuple[float, float, float]] = deque(maxlen=2400)
        self._browser_audio_clock: deque[tuple[float, float, float]] = deque(maxlen=2400)
        self._word_start: Optional[float] = None
        self._word_end: Optional[float] = None
        self._completed_audio_end = -1.0
        self._closing = False

    def _map_audio_time(self, seconds: Optional[float]) -> Optional[float]:
        if seconds is None:
            return None
        for end, received, duration in self._audio_clock:
            if end - duration - 0.001 <= seconds <= end + 0.001:
                return received - max(0.0, end - seconds)
        return None

    def _word_timing(self, words: list[dict]) -> None:
        if not words:
            return
        start, end = float(words[0]["start"]), float(words[-1]["end"])
        self._word_start = start if self._word_start is None else min(self._word_start, start)
        self._word_end = end if self._word_end is None else max(self._word_end, end)

    def _browser_word_end(self, seconds):
        if seconds is not None:
            for end, captured_ms, duration in self._browser_audio_clock:
                if end-duration-.001 <= seconds <= end+.001:
                    return captured_ms - max(0, end-seconds)*1000
        return None

    @abstractmethod
    def build_url(self) -> str:
        """Return sanitized WebSocket endpoint URL with model-specific query params."""

    @abstractmethod
    async def finalize(self) -> None:
        """Flush current utterance/turn on the remote stream."""

    @abstractmethod
    def reset_turn_buffers(self) -> None:
        """Clear partial/segment state (e.g., on reset or echo guard)."""

    @abstractmethod
    async def _keepalive_loop(self) -> None:
        """Maintain connection during extended silence."""

    @abstractmethod
    async def _receive_loop(self) -> None:
        """Consume provider-specific WebSocket frames."""

    async def connect(self) -> bool:
        url = self.build_url()
        if not self._api_key:
            self.connected = False
            self.last_diagnostics = DeepgramHandshakeDiagnostics(
                connected=False,
                err_code="MISSING_API_KEY",
                err_msg="DEEPGRAM_API_KEY is empty or not configured in .env",
                sanitized_url=url,
                model=self._config.model,
            )
            await self._on_error(self.last_diagnostics.format_error())
            return False

        last_exc: Optional[Exception] = None
        for attempt in range(2):
            try:
                self._ws = await asyncio.wait_for(
                    websockets.connect(
                        url,
                        additional_headers={"Authorization": f"Token {self._api_key}"},
                        ping_interval=10,
                        ping_timeout=5,
                    ),
                    timeout=self._config.timeout_seconds,
                )
                req_id = ""
                resp = getattr(self._ws, "response", None)
                if resp and getattr(resp, "headers", None):
                    req_id = resp.headers.get("dg-request-id", "")
                self.connected = True
                self.last_diagnostics = DeepgramHandshakeDiagnostics(
                    connected=True,
                    http_status=101,
                    request_id=req_id,
                    sanitized_url=url,
                    model=self._config.model,
                )
                self._last_send_ts = time.monotonic()
                # Nova requires an initial audio frame; KeepAlive alone is insufficient.
                # This is controlled silence, never captured room noise.
                await self.send_audio(bytes(int(self._config.sample_rate * 2 * .1)))
                self._recv_task = asyncio.create_task(self._receive_loop())
                self._keepalive_task = asyncio.create_task(self._keepalive_loop())
                logger.info(
                    "Deepgram streaming STT connected (model=%s, request_id=%s)",
                    self._config.model,
                    req_id or "n/a",
                )
                return True
            except InvalidStatus as exc:
                # Deterministic HTTP rejection (e.g. 400 / 401 / 403) — do not retry
                last_exc = exc
                break
            except (TimeoutError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                break
            except Exception as exc:
                last_exc = exc
                break

        self.connected = False
        assert last_exc is not None
        self.last_diagnostics = extract_deepgram_diagnostics(
            last_exc,
            sanitized_url=url,
            model=self._config.model,
        )
        err_text = self.last_diagnostics.format_error()
        logger.warning("%s", err_text)
        await self._on_error(err_text)
        return False

    async def send_audio(self, pcm16_bytes: bytes, received_mono: Optional[float] = None, browser_end_ms: Optional[float] = None) -> None:
        if self._ws and self.connected:
            try:
                now = time.monotonic()
                self._last_send_ts = now
                duration = len(pcm16_bytes) / (2 * self._config.sample_rate)
                self._audio_seconds += duration
                self._audio_clock.append((self._audio_seconds, received_mono or now, duration))
                if browser_end_ms is not None:
                    self._browser_audio_clock.append((self._audio_seconds, browser_end_ms, duration))
                if compute_rms(pcm16_bytes) >= self._config.vad_rms_threshold:
                    self._last_voiced_send_ts = now
                await self._ws.send(pcm16_bytes)
                self.audio_bytes_sent += len(pcm16_bytes)
            except Exception as exc:
                self.connected = False
                await self._on_error(f"Deepgram send error: {exc}")

    async def close(self) -> None:
        self._closing = True
        self.connected = False
        self.reset_turn_buffers()
        for task in (self._recv_task, self._keepalive_task):
            if task and not task.done():
                task.cancel()
        if self._ws:
            try:
                await self._ws.send(json.dumps({"type": "CloseStream"}))
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    def _is_duplicate(self, text: str) -> bool:
        now = time.monotonic()
        low = text.strip().lower()
        for prev_text, prev_ts in self._recent_finals:
            if prev_text == low and (now - prev_ts) < 1.2:
                return True
        return False


class DeepgramStreamingClient(_BaseDeepgramClient):
    """Deepgram Nova-3 (/v1/listen) streaming client with segment accumulation & UtteranceEnd."""

    MIN_UTTERANCE_END_MS = 1000

    def __init__(
        self,
        api_key: str,
        config: STTConfig,
        on_result: Callable[[STTResult], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._segment_buffer: list[str] = []
        self._segment_confs: list[float] = []
        self._first_segment_final_ts: Optional[float] = None
        self._utterance_flush_task: Optional[asyncio.Task] = None
        self._epoch: int = 0
        self._segment_seq: int = 0
        self._stt_turn_seq: int = 0
        self._speech_active: bool = False
        self._last_interim_text: str = ""
        super().__init__(api_key, config, on_result, on_error)

    def build_query_params(self) -> list[tuple[str, str]]:
        model = self._config.model or "nova-3"
        # Deepgram requires utterance_end_ms >= 1000ms (step size) and interim_results=true
        utt_end_ms = max(self.MIN_UTTERANCE_END_MS, int(self._config.utterance_end_ms or 1000))
        params: list[tuple[str, str]] = [
            ("model", model),
            ("encoding", "linear16"),
            ("sample_rate", str(self._config.sample_rate)),
            ("channels", "1"),
            ("language", self._config.language or "en-US"),
            ("interim_results", "true"),
            ("punctuate", "true"),
            ("smart_format", "true"),
            ("vad_events", "true"),
            ("endpointing", str(self._config.endpointing_ms)),
            ("utterance_end_ms", str(utt_end_ms)),
        ]
        for kt in MEDICARE_KEYTERMS:
            params.append(("keyterm", kt))
        return params

    def build_url(self) -> str:
        return f"wss://api.deepgram.com/v1/listen?{urlencode(self.build_query_params())}"

    def _combined_buffer_text(self) -> str:
        combined = ""
        for seg in self._segment_buffer:
            combined = merge_transcript_segments(combined, seg)
        return combined.strip()

    def reset_turn_buffers(self) -> None:
        self._epoch += 1
        self._segment_buffer.clear()
        self._segment_confs.clear()
        self._first_segment_final_ts = None
        self._speech_onset_ts = None
        self._speech_active = False
        self._last_interim_text = ""
        self._word_start = None
        self._word_end = None
        self._completed_audio_end = self._audio_seconds
        if self._utterance_flush_task and not self._utterance_flush_task.done():
            self._utterance_flush_task.cancel()
        self._utterance_flush_task = None

    async def finalize(self) -> None:
        if self._ws and self.connected:
            try:
                await self._ws.send(json.dumps({"type": "Finalize"}))
            except Exception:
                pass

    async def _keepalive_loop(self) -> None:
        try:
            while self.connected and self._ws:
                await asyncio.sleep(4.0)
                if self.connected and self._ws and (time.monotonic() - self._last_send_ts) >= 3.5:
                    await self._ws.send(json.dumps({"type": "KeepAlive"}))
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    def _schedule_fallback_flush(self, delay_sec: Optional[float] = None, require_silence: bool = False) -> None:
        if self._utterance_flush_task and not self._utterance_flush_task.done():
            self._utterance_flush_task.cancel()
        expected_epoch = self._epoch
        eff_delay = (
            delay_sec
            if delay_sec is not None
            else max(1.25, (self._config.utterance_end_ms or 1200) / 1000.0 + 0.15)
        )

        async def _delayed() -> None:
            try:
                await asyncio.sleep(eff_delay)
                if expected_epoch == self._epoch:
                    if require_silence and time.monotonic() - self._last_voiced_send_ts < self._config.endpointing_ms / 1000:
                        self._schedule_fallback_flush()
                        return
                    await self._flush_accumulated_segments(expected_epoch=expected_epoch)
            except asyncio.CancelledError:
                pass

        self._utterance_flush_task = asyncio.create_task(_delayed())

    async def _flush_accumulated_segments(self, expected_epoch: Optional[int] = None) -> None:
        if expected_epoch is not None and expected_epoch != self._epoch:
            return
        if self._utterance_flush_task and not self._utterance_flush_task.done():
            current = asyncio.current_task()
            if self._utterance_flush_task is not current:
                self._utterance_flush_task.cancel()
        self._utterance_flush_task = None

        if not self._segment_buffer:
            return
        combined_count = len(self._segment_buffer)
        full_text = self._combined_buffer_text()
        avg_conf = (
            sum(self._segment_confs) / len(self._segment_confs)
            if self._segment_confs
            else 1.0
        )
        self._segment_buffer.clear()
        self._segment_confs.clear()
        self._last_interim_text = ""
        now = time.monotonic()
        lat_ms = max(0.0, (now - self._last_send_ts) * 1000.0)
        speech_start = self._map_audio_time(self._word_start)
        speech_end = self._map_audio_time(self._word_end)
        audio_end = self._word_end
        ep_ms = max(0.0, (now - speech_end) * 1000.0) if speech_end is not None else 0.0
        fin_ms = (
            max(0.0, (now - self._first_segment_final_ts) * 1000.0)
            if self._first_segment_final_ts is not None
            else lat_ms
        )
        self._first_segment_final_ts = None
        dur_ms = (
            max(0.0, (self._word_end - self._word_start) * 1000.0)
            if self._word_start is not None and self._word_end is not None
            else 0.0
        )
        self._speech_onset_ts = None
        self._word_start = None
        self._word_end = None
        previous_audio_end = self._completed_audio_end
        if audio_end is not None:
            self._completed_audio_end = max(self._completed_audio_end, audio_end)

        # A new timestamped "yes" is a new answer, even if its text repeats.
        is_dup = (audio_end <= previous_audio_end + .001) if audio_end is not None else self._is_duplicate(full_text)
        meaningful = (
            _is_meaningful_deepgram_text(full_text, avg_conf, self._config.min_confidence)
            and not is_dup
        )
        if not full_text:
            return
        if meaningful:
            self._recent_finals.append((full_text.lower(), now))
        self._stt_turn_seq += 1
        await self._on_result(
            STTResult(
                text=full_text,
                is_final=True,
                speech_final=True,
                confidence=avg_conf,
                speech_detected=True,
                meaningful=meaningful,
                is_duplicate=is_dup,
                latency_ms=lat_ms,
                endpointing_latency_ms=ep_ms,
                speech_start_mono=speech_start,
                speech_end_mono=speech_end,
                audio_end_seconds=audio_end,
                browser_speech_end_ms=self._browser_word_end(audio_end),
                finalization_latency_ms=fin_ms if fin_ms > 0 else lat_ms,
                utterance_duration_ms=dur_ms,
                provider_used="deepgram",
                model_used=self._config.model or "nova-3",
                segment_id=self._segment_seq,
                turn_id=self._stt_turn_seq,
                combined_segments=combined_count,
                epoch=self._epoch,
            )
        )

    async def _receive_loop(self) -> None:
        try:
            async for raw_msg in self._ws:
                if not isinstance(raw_msg, str):
                    continue
                rx_epoch = self._epoch
                data = json.loads(raw_msg)
                msg_type = data.get("type", "")
                if msg_type == "Results":
                    if rx_epoch != self._epoch:
                        continue
                    alts = data.get("channel", {}).get("alternatives", [])
                    transcript = (alts[0].get("transcript") or "").strip() if alts else ""
                    conf = float(alts[0].get("confidence", 1.0) or 1.0) if alts else 1.0
                    is_final = bool(data.get("is_final", False))
                    speech_final = bool(data.get("speech_final", False))
                    now = time.monotonic()
                    lat_ms = max(0.0, (now - self._last_send_ts) * 1000.0)
                    words = alts[0].get("words", []) if alts else []
                    if words and float(words[-1].get("end", 0)) <= self._completed_audio_end + 0.001:
                        continue
                    if transcript:
                        self._word_timing(words)

                    if transcript and self._speech_onset_ts is None:
                        self._speech_onset_ts = now

                    if not is_final:
                        if not transcript:
                            continue
                        if self._utterance_flush_task and transcript != self._combined_buffer_text():
                            self._utterance_flush_task.cancel()
                            self._utterance_flush_task = None
                        self._speech_active = True
                        self._last_interim_text = transcript
                        preview = merge_transcript_segments(self._combined_buffer_text(), transcript)
                        await self._on_result(
                            STTResult(
                                partial=preview,
                                is_final=False,
                                speech_final=False,
                                confidence=conf,
                                speech_detected=True,
                                meaningful=_is_meaningful_deepgram_text(preview, 1.0, 0.0),
                                latency_ms=lat_ms,
                                provider_used="deepgram",
                                model_used=self._config.model or "nova-3",
                                segment_id=self._segment_seq,
                                turn_id=self._stt_turn_seq,
                                combined_segments=max(1, len(self._segment_buffer)),
                                epoch=self._epoch,
                            )
                        )
                    else:
                        if transcript:
                            if self._first_segment_final_ts is None:
                                self._first_segment_final_ts = now
                            self._segment_seq += 1
                            self._segment_buffer.append(transcript)
                            self._segment_confs.append(conf)
                            self._last_interim_text = ""
                        # Empty final events must never discard accumulated segments
                        if speech_final or bool(data.get("from_finalize", False)):
                            self._speech_active = False
                            if self._segment_buffer:
                                await self._flush_accumulated_segments(expected_epoch=rx_epoch)
                        elif self._segment_buffer:
                            preview = self._combined_buffer_text()
                            await self._on_result(
                                STTResult(
                                    partial=preview,
                                    is_final=False,
                                    speech_final=False,
                                    confidence=conf,
                                    speech_detected=True,
                                    meaningful=_is_meaningful_deepgram_text(preview, 1.0, 0.0),
                                    latency_ms=lat_ms,
                                    provider_used="deepgram",
                                    model_used=self._config.model or "nova-3",
                                    segment_id=self._segment_seq,
                                    turn_id=self._stt_turn_seq,
                                    combined_segments=len(self._segment_buffer),
                                    epoch=self._epoch,
                                )
                            )
                            # A stable final short answer plus acoustic silence is enough;
                            # longer/unfinished clauses retain the existing fallback window.
                            short = re.fullmatch(r"(?:hello|hi|yes|no|okay|sure|both|neither|part [ab])[.!?]*", preview.lower().strip())
                            self._schedule_fallback_flush(max(.3, self._config.endpointing_ms / 1000) if short else None, require_silence=bool(short))
                elif msg_type == "SpeechStarted":
                    if rx_epoch != self._epoch:
                        continue
                    self._speech_active = True
                    if self._utterance_flush_task:
                        self._utterance_flush_task.cancel()
                        self._utterance_flush_task = None
                    if self._speech_onset_ts is None:
                        self._speech_onset_ts = time.monotonic()
                    preview = merge_transcript_segments(
                        self._combined_buffer_text(), self._last_interim_text
                    )
                    await self._on_result(
                        STTResult(
                            partial=preview,
                            is_final=False,
                            speech_final=False,
                            speech_detected=True,
                            meaningful=False,
                            provider_used="deepgram",
                            model_used=self._config.model or "nova-3",
                            segment_id=self._segment_seq,
                            turn_id=self._stt_turn_seq,
                            combined_segments=max(1, len(self._segment_buffer)),
                            epoch=self._epoch,
                        )
                    )
                elif msg_type == "UtteranceEnd":
                    if rx_epoch != self._epoch:
                        continue
                    self._speech_active = False
                    await self._flush_accumulated_segments(expected_epoch=rx_epoch)
                elif msg_type == "Error":
                    desc = data.get("description") or data.get("message") or str(data)
                    await self._on_error(f"Deepgram Nova-3 error: {desc}")
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if self.connected:
                self.connected = False
                await self._on_error(f"Deepgram Nova-3 stream closed: {exc}")
        finally:
            if self.connected and not self._closing:
                self.connected = False
                await self._on_error("Deepgram Nova-3 stream ended")


class DeepgramFluxClient(_BaseDeepgramClient):
    """Separate Deepgram Flux (/v2/listen) native turn-detection streaming client."""

    def __init__(
        self,
        api_key: str,
        config: STTConfig,
        on_result: Callable[[STTResult], Awaitable[None]],
        on_error: Callable[[str], Awaitable[None]],
    ) -> None:
        self._completed_turn_indices: deque[int] = deque(maxlen=32)
        super().__init__(api_key, config, on_result, on_error)

    def build_query_params(self) -> list[tuple[str, str]]:
        # Flux v2 strictly uses its own minimal parameter dictionary (never Nova-3 v1 params)
        model = self._config.model if "flux" in (self._config.model or "").lower() else "flux-general-en"
        return [
            ("model", model),
            ("encoding", "linear16"),
            ("sample_rate", str(self._config.sample_rate)),
        ]

    def build_url(self) -> str:
        return f"wss://api.deepgram.com/v2/listen?{urlencode(self.build_query_params())}"

    def reset_turn_buffers(self) -> None:
        self._speech_onset_ts = None
        self._word_start = None
        self._word_end = None

    async def finalize(self) -> None:
        if self._ws and self.connected:
            try:
                await self._ws.send(json.dumps({"type": "ForceEndTurn"}))
            except Exception:
                pass

    async def _keepalive_loop(self) -> None:
        """Flux v2 rejects v1 JSON KeepAlive; send 100ms PCM16 silence frames when idle."""
        silent_100ms = b"\x00" * int(self._config.sample_rate * 2 * 0.10)
        try:
            while self.connected and self._ws:
                await asyncio.sleep(3.5)
                if self.connected and self._ws and (time.monotonic() - self._last_send_ts) >= 3.2:
                    await self.send_audio(silent_100ms)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _receive_loop(self) -> None:
        try:
            async for raw_msg in self._ws:
                if not isinstance(raw_msg, str):
                    continue
                data = json.loads(raw_msg)
                msg_type = data.get("type", "")
                if msg_type == "TurnInfo":
                    event_name = data.get("event", "")
                    transcript = (data.get("transcript") or "").strip()
                    turn_index = data.get("turn_index")
                    eot_conf = float(data.get("end_of_turn_confidence", 0.95) or 0.95)
                    now = time.monotonic()
                    lat_ms = max(0.0, (now - self._last_send_ts) * 1000.0)

                    if not transcript:
                        continue
                    if self._speech_onset_ts is None:
                        self._speech_onset_ts = now

                    if event_name == "EndOfTurn":
                        if isinstance(turn_index, int):
                            if turn_index in self._completed_turn_indices:
                                continue
                            self._completed_turn_indices.append(turn_index)
                        # No word-level timing is available in every Flux event.
                        # Never turn time since a stale StartOfTurn into speech duration.
                        dur_ms = 0.0
                        self._speech_onset_ts = None
                        is_dup = self._is_duplicate(transcript)
                        meaningful = (
                            _is_meaningful_deepgram_text(transcript, 0.95, self._config.min_confidence)
                            and not is_dup
                        )
                        if meaningful:
                            self._recent_finals.append((transcript.lower(), now))
                        await self._on_result(
                            STTResult(
                                text=transcript,
                                is_final=True,
                                speech_final=True,
                                confidence=round(max(0.5, eot_conf), 2),
                                speech_detected=True,
                                meaningful=meaningful,
                                is_duplicate=is_dup,
                                latency_ms=lat_ms,
                                utterance_duration_ms=dur_ms,
                                provider_used="deepgram",
                                model_used=self._config.model or "flux-general-en",
                            )
                        )
                    elif event_name in {"StartOfTurn", "Update", "EagerEndOfTurn", "TurnResumed"}:
                        await self._on_result(
                            STTResult(
                                partial=transcript,
                                is_final=False,
                                speech_final=False,
                                confidence=round(eot_conf, 2),
                                speech_detected=True,
                                meaningful=_is_meaningful_deepgram_text(transcript, 1.0, 0.0),
                                latency_ms=lat_ms,
                                provider_used="deepgram",
                                model_used=self._config.model or "flux-general-en",
                            )
                        )
                elif msg_type == "Error":
                    desc = data.get("description") or data.get("message") or str(data)
                    await self._on_error(f"Deepgram Flux error: {desc}")
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if self.connected:
                self.connected = False
                await self._on_error(f"Deepgram Flux stream closed: {exc}")
        finally:
            if self.connected and not self._closing:
                self.connected = False
                await self._on_error("Deepgram Flux stream ended")


def create_deepgram_client(
    api_key: str,
    config: STTConfig,
    on_result: Callable[[STTResult], Awaitable[None]],
    on_error: Callable[[str], Awaitable[None]],
) -> _BaseDeepgramClient:
    """Instantiate the dedicated Flux v2 or Nova-3 v1 streaming client."""
    if "flux" in (config.model or "").lower():
        return DeepgramFluxClient(api_key, config, on_result=on_result, on_error=on_error)
    return DeepgramStreamingClient(api_key, config, on_result=on_result, on_error=on_error)


class VoskModelManager:
    """Loads and shares a single Vosk model instance across all sessions."""

    DEFAULT_PATHS = [
        "vosk-model-en-us-0.22",
        "vosk-model-small-en-us-0.15",
    ]

    @staticmethod
    def _is_valid_vosk_dir(path: str) -> bool:
        return (
            os.path.isdir(path)
            and os.path.isdir(os.path.join(path, "am"))
            and os.path.isdir(os.path.join(path, "conf"))
            and os.path.isdir(os.path.join(path, "graph"))
        )

    def __init__(self, model_paths: Optional[list[str]] = None) -> None:
        self.model: Optional[Model] = None
        self.model_name: Optional[str] = None
        self.model_path: Optional[str] = None
        for path in model_paths or self.DEFAULT_PATHS:
            if not self._is_valid_vosk_dir(path):
                continue
            try:
                self.model = Model(path)
                self.model_name = path
                self.model_path = os.path.abspath(path)
                logger.info("Vosk STT model loaded from '%s' (%s)", path, self.model_path)
                break
            except Exception as exc:
                logger.warning("Failed to load Vosk model at '%s': %s", path, exc)
                continue
        if self.model is None:
            logger.warning("No valid Vosk model directory found; STT audio recognition offline.")

    def create_session(self, sample_rate: int, config: STTConfig) -> VoskSTTSession:
        return VoskSTTSession(
            self.model,
            sample_rate,
            config,
            model_name=self.model_name or "unavailable",
        )
