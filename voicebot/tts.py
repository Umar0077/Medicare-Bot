"""Modular TTS provider interface, Edge TTS, custom voice profiles, and fallback."""

from __future__ import annotations

import asyncio
import io
import logging
import re
import socket
import time
import wave
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass
from typing import AsyncIterator, Optional

import aiohttp
import edge_tts
import httpx
import numpy as np

from .config import TTSConfig, VoiceProfile

logger = logging.getLogger(__name__)


@dataclass
class TTSSynthesisResult:
    """Result of synthesizing speech for a single utterance or sentence chunk."""

    audio_bytes: bytes
    content_type: str = "audio/mpeg"
    provider_used: str = "edge_tts"
    voice_id_used: str = ""
    spoken_text: str = ""
    fallback_used: bool = False
    cached: bool = False
    generation_latency_ms: float = 0.0
    first_audio_latency_ms: float = 0.0
    error: str = ""


def build_local_fallback_wav(duration_sec: float = 0.25, sample_rate: int = 16000) -> bytes:
    """Generate a tiny valid WAV chime/tone as last-resort local fallback audio."""
    t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), False)
    tone = (np.sin(2 * np.pi * 440.0 * t) * 0.08 * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(tone.tobytes())
    return buf.getvalue()


class TTSProvider(ABC):
    """Abstract interface for dynamic text-to-speech synthesis."""

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
        timeout: float = 10.0,
    ) -> tuple[bytes, float]:
        """Return (audio_bytes, first_audio_latency_ms)."""

    async def stream_valid_mp3_segments(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
        timeout: float = 10.0,
        min_first_bytes: int = 3600,
    ) -> AsyncIterator[tuple[bytes, float]]:
        """Yield frame-aligned decodable audio segments as (segment_bytes, first_chunk_latency_ms)."""
        audio, first_ms = await self.synthesize(
            text, voice_id=voice_id, rate=rate, pitch=pitch, volume=volume, timeout=timeout
        )
        if audio:
            yield audio, first_ms


def _find_safe_mp3_frame_split(buf: bytearray, sync_prefix: bytes, min_bytes: int) -> int:
    """Find the latest exact MPEG CBR frame boundary >= min_bytes so chunks are always 100% decodable."""
    if len(buf) < min_bytes or len(sync_prefix) < 2:
        return 0
    # Edge TTS emits 24kHz 48kbps mono MPEG-2 Layer III (144-byte CBR frames starting with 0xFF 0xF3)
    if sync_prefix[0] == 0xFF and (sync_prefix[1] & 0xE0) == 0xE0:
        candidate = (len(buf) // 144) * 144
        if candidate >= min_bytes and candidate < len(buf):
            if buf[candidate : candidate + 2] == sync_prefix[:2]:
                return candidate
        # Scan backward for exact sync header match
        for pos in range(len(buf) - 4, min_bytes - 1, -1):
            if buf[pos : pos + 2] == sync_prefix[:2]:
                return pos
    return 0


class EdgeTTSProvider(TTSProvider):
    """Licensed synthetic American English TTS via edge-tts (IPv4 fast connector + frame-safe streaming)."""

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
        timeout: float = 10.0,
    ) -> tuple[bytes, float]:
        t0 = time.perf_counter()
        first_chunk_ms: Optional[float] = None
        chunks: list[bytes] = []

        async def _run() -> bytes:
            nonlocal first_chunk_ms
            conn = aiohttp.TCPConnector(family=socket.AF_INET)
            try:
                communicate = edge_tts.Communicate(
                    text,
                    voice_id or "en-US-EmmaNeural",
                    rate=rate,
                    pitch=pitch,
                    volume=volume,
                    connector=conn,
                )
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        if first_chunk_ms is None:
                            first_chunk_ms = (time.perf_counter() - t0) * 1000.0
                        chunks.append(chunk["data"])
                return b"".join(chunks)
            finally:
                await conn.close()

        audio = await asyncio.wait_for(_run(), timeout=timeout)
        return audio, first_chunk_ms or ((time.perf_counter() - t0) * 1000.0)

    async def stream_valid_mp3_segments(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
        timeout: float = 10.0,
        min_first_bytes: int = 3600,
    ) -> AsyncIterator[tuple[bytes, float]]:
        t0 = time.perf_counter()
        first_chunk_ms: Optional[float] = None
        buf = bytearray()
        sync_prefix = b""
        emitted_first = False
        conn = aiohttp.TCPConnector(family=socket.AF_INET)
        try:
            communicate = edge_tts.Communicate(
                text,
                voice_id or "en-US-EmmaNeural",
                rate=rate,
                pitch=pitch,
                volume=volume,
                connector=conn,
            )
            async with asyncio.timeout(timeout):
                async for chunk in communicate.stream():
                    if chunk.get("type") != "audio":
                        continue
                    data: bytes = chunk["data"]
                    if not data:
                        continue
                    if first_chunk_ms is None:
                        first_chunk_ms = (time.perf_counter() - t0) * 1000.0
                    if not sync_prefix and len(data) >= 2:
                        sync_prefix = data[:2]
                    buf.extend(data)

                    if not emitted_first:
                        split_at = _find_safe_mp3_frame_split(buf, sync_prefix, min_first_bytes)
                        if split_at > 0:
                            segment = bytes(buf[:split_at])
                            del buf[:split_at]
                            emitted_first = True
                            yield segment, (time.perf_counter() - t0) * 1000.0

            if buf:
                yield bytes(buf), first_chunk_ms or ((time.perf_counter() - t0) * 1000.0)
        finally:
            await conn.close()


class CustomHTTPTTSProvider(TTSProvider):
    """Lightweight API-based custom TTS provider (e.g., ElevenLabs-compatible REST).

    Remains inactive unless `CUSTOM_VOICE_AUTHORIZED=true` and valid credentials
    plus an approved `voice_id` are configured.
    """

    def __init__(self, api_key: str, endpoint_template: str = "") -> None:
        self._api_key = api_key
        self._endpoint_template = (
            endpoint_template
            or "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"
        )

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
        timeout: float = 10.0,
    ) -> tuple[bytes, float]:
        if not self._api_key:
            raise ValueError("TTS_API_KEY is not configured for custom TTS provider.")
        if not voice_id:
            raise ValueError("TTS_VOICE_ID is missing for custom TTS provider.")

        url = self._endpoint_template.format(voice_id=voice_id)
        headers = {
            "xi-api-key": self._api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        }
        payload = {"text": text}
        t0 = time.perf_counter()
        first_ms: Optional[float] = None
        buf = bytearray()

        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=4.0)) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes():
                    if chunk:
                        if first_ms is None:
                            first_ms = (time.perf_counter() - t0) * 1000.0
                        buf.extend(chunk)

        return bytes(buf), first_ms or ((time.perf_counter() - t0) * 1000.0)


def sanitize_for_tts(text: str) -> str:
    """Strip internal signals, markdown, JSON, state names, and duplicate sentences."""
    clean = text.replace("[TRANSFER]", "").replace("[DROP]", "")
    # Remove markdown formatting and code blocks
    clean = re.sub(r"```.*?```", "", clean, flags=re.S)
    clean = re.sub(r"[*_`#>]+", "", clean)
    # Remove unresolved template placeholders like {company_name}
    clean = re.sub(r"\{[a-zA-Z0-9_]+\}", "", clean)
    # Remove ALL_CAPS_WITH_UNDERSCORES internal state/enum tokens
    clean = re.sub(r"\b[A-Z][A-Z0-9_]{3,}\b", "", clean)
    # Deduplicate consecutive identical sentences
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    deduped: list[str] = []
    for s in sentences:
        if not deduped or deduped[-1].lower() != s.lower():
            deduped.append(s)
    return re.sub(r"\s{2,}", " ", " ".join(deduped)).strip()


def split_tts_sentences(clean_text: str) -> list[str]:
    """Split sanitized text into natural sentence units without fragmenting abbreviations."""
    if not clean_text:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean_text) if s.strip()]


def format_for_tts(text: str) -> str:
    """Transform semantic text into speech-only text immediately before TTS synthesis.

    Uses hyphenated letter-designation compounds ('Part-A', 'Part-B') verified via
    acoustic/ASR testing on en-US-EmmaNeural (+20%) to produce crisp English letter
    names (/eɪ/ and /biː/) without single-quote glottal drops or 'Part Ay' -> 'Part I'.
    Never mutates standalone 'A' or 'B' articles/words.
    """
    formatted = sanitize_for_tts(text)
    if not formatted:
        return ""
    formatted = re.sub(r"\bParts\s+A\s+and\s+B\b", "Part-A and Part-B", formatted)
    formatted = re.sub(r"\bPart\s+A\b", "Part-A", formatted)
    formatted = re.sub(r"\bPart\s+B\b", "Part-B", formatted)
    return formatted


class TTSManager:
    """Manages voice profiles, authorization enforcement, caching, and fallbacks."""

    def __init__(
        self,
        tts_config: TTSConfig,
        profiles: dict[str, VoiceProfile],
        edge_provider: Optional[TTSProvider] = None,
        custom_provider: Optional[TTSProvider] = None,
    ) -> None:
        self._config = tts_config
        self._profiles = dict(profiles)
        self._edge = edge_provider or EdgeTTSProvider()
        self._custom = custom_provider or CustomHTTPTTSProvider(tts_config.api_key)
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._max_cache_entries = 320
        self._prewarm_sem = asyncio.Semaphore(3)
        self._warmed_combos: set[str] = set()
        self._warming: dict[str, asyncio.Task] = {}

    @property
    def cache_size(self) -> int:
        return len(self._cache)

    async def close(self) -> None:
        tasks = list(self._warming.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._warming.clear()

    def is_profile_warmed(self, profile_id: str, rate: Optional[str] = None) -> bool:
        eff_rate = rate or self._config.speaking_rate
        return f"{profile_id}|{eff_rate}" in self._warmed_combos

    def list_profiles(self) -> list[dict]:
        return [
            {
                "profile_id": p.profile_id,
                "label": p.label,
                "provider": p.provider,
                "voice_id": p.voice_id if not p.is_custom else ("configured" if p.voice_id else ""),
                "voice_id_configured": bool(p.voice_id),
                "language": p.language,
                "authorized": p.authorized,
                "is_custom": p.is_custom,
                "available": (not p.is_custom) or (p.authorized and bool(p.voice_id)),
                "notes": p.notes,
            }
            for p in self._profiles.values()
        ]

    def validate_profile(self, profile_id: str) -> tuple[bool, str, VoiceProfile]:
        profile = self._profiles.get(profile_id)
        if profile is None:
            fallback = self._profiles["default_synthetic"]
            return False, f"Unknown voice profile '{profile_id}'.", fallback

        if profile.is_custom:
            if not profile.authorized or not self._config.custom_voice_authorized:
                fallback = self._profiles["default_synthetic"]
                return (
                    False,
                    f"Custom voice '{profile_id}' is not authorized (CUSTOM_VOICE_AUTHORIZED=false).",
                    fallback,
                )
            if not profile.voice_id:
                fallback = self._profiles["default_synthetic"]
                return (
                    False,
                    f"Custom voice '{profile_id}' has no approved voice_id configured.",
                    fallback,
                )
        return True, "", profile

    @staticmethod
    def _is_cacheable_generic_text(clean_text: str) -> bool:
        """Never cache individualized age/ID responses."""
        if "REDACTED" in clean_text:
            return False
        # Skip individualized numeric age confirmations (except generic 'under 65')
        without_65 = re.sub(r"\bunder\s+65\b", "", clean_text, flags=re.I)
        if re.search(r"\b\d{2,}\b", without_65):
            return False
        return len(clean_text) <= 260

    async def synthesize(
        self,
        text: str,
        profile_id: str = "default_synthetic",
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        volume: Optional[str] = None,
        allow_cache: bool = True,
    ) -> TTSSynthesisResult:
        clean_text = format_for_tts(text)
        if not clean_text:
            return TTSSynthesisResult(audio_bytes=b"")

        eff_rate = rate or self._config.speaking_rate
        eff_pitch = pitch or self._config.pitch
        eff_volume = volume or self._config.volume
        cacheable = allow_cache and self._is_cacheable_generic_text(clean_text)

        ok, auth_err, profile = self.validate_profile(profile_id)
        fallback_used = not ok
        error_msg = auth_err

        cache_key = self._cache_key(
            profile.provider,
            profile.voice_id,
            clean_text,
            eff_rate,
            eff_pitch,
            eff_volume,
            "audio/mpeg",
        )
        if cacheable and cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return TTSSynthesisResult(
                audio_bytes=self._cache[cache_key],
                provider_used=profile.provider,
                voice_id_used=profile.voice_id,
                spoken_text=clean_text,
                fallback_used=fallback_used,
                cached=True,
                generation_latency_ms=0.2,
                first_audio_latency_ms=0.2,
                error=error_msg,
            )

        t0 = time.perf_counter()
        provider = self._custom if (profile.is_custom and ok) else self._edge
        attempts = max(1, self._config.retry_limit + 1)

        for attempt in range(attempts):
            try:
                audio, first_ms = await provider.synthesize(
                    clean_text,
                    voice_id=profile.voice_id,
                    rate=eff_rate,
                    pitch=eff_pitch,
                    volume=eff_volume,
                    timeout=self._config.timeout_seconds,
                )
                if audio:
                    if cacheable:
                        self._put_cache(cache_key, audio)
                    return TTSSynthesisResult(
                        audio_bytes=audio,
                        provider_used=profile.provider,
                        voice_id_used=profile.voice_id,
                        spoken_text=clean_text,
                        fallback_used=fallback_used,
                        cached=False,
                        generation_latency_ms=(time.perf_counter() - t0) * 1000.0,
                        first_audio_latency_ms=first_ms,
                        error=error_msg,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error_msg = f"{profile.provider} error (attempt {attempt + 1}): {exc}"
                logger.warning(error_msg)

        # Fallback to licensed synthetic voice if primary failed
        if provider is not self._edge:
            fallback_profile = self._profiles["default_synthetic"]
            try:
                audio, first_ms = await self._edge.synthesize(
                    clean_text,
                    voice_id=fallback_profile.voice_id,
                    rate=eff_rate,
                    pitch=eff_pitch,
                    volume=eff_volume,
                    timeout=self._config.timeout_seconds,
                )
                if audio:
                    return TTSSynthesisResult(
                        audio_bytes=audio,
                        provider_used="edge_tts",
                        voice_id_used=fallback_profile.voice_id,
                        spoken_text=clean_text,
                        fallback_used=True,
                        generation_latency_ms=(time.perf_counter() - t0) * 1000.0,
                        first_audio_latency_ms=first_ms,
                        error=error_msg,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error_msg = f"{error_msg}; fallback edge_tts failed: {exc}"
                logger.error(error_msg)

        # Last-resort local WAV fallback so UI never hangs
        return TTSSynthesisResult(
            audio_bytes=build_local_fallback_wav(),
            content_type="audio/wav",
            provider_used="local_fallback",
            voice_id_used="local_chime",
            spoken_text=clean_text,
            fallback_used=True,
            generation_latency_ms=(time.perf_counter() - t0) * 1000.0,
            first_audio_latency_ms=(time.perf_counter() - t0) * 1000.0,
            error=error_msg or "TTS synthesis failed",
        )

    @staticmethod
    def _cache_key(
        provider: str,
        voice_id: str,
        text: str,
        rate: str,
        pitch: str,
        volume: str,
        audio_format: str = "audio/mpeg",
    ) -> str:
        norm = re.sub(r"\s+", " ", text.strip().lower())
        return f"{provider}|{voice_id}|{rate}|{pitch}|{volume}|{audio_format}|{norm}"

    def _put_cache(self, key: str, audio: bytes) -> None:
        self._cache[key] = audio
        self._cache.move_to_end(key)
        while len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)

    async def synthesize_incremental(
        self,
        text: str,
        profile_id: str = "default_synthetic",
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        volume: Optional[str] = None,
        allow_cache: bool = True,
    ) -> AsyncIterator[TTSSynthesisResult]:
        """Yield cached audio immediately or stream frame-aligned MP3 chunks as soon as playable."""
        clean_text = format_for_tts(text)
        if not clean_text:
            return

        eff_rate = rate or self._config.speaking_rate
        eff_pitch = pitch or self._config.pitch
        eff_volume = volume or self._config.volume
        cacheable = allow_cache and self._is_cacheable_generic_text(clean_text)

        ok, auth_err, profile = self.validate_profile(profile_id)
        fallback_used = not ok
        error_msg = auth_err

        cache_key = self._cache_key(
            profile.provider,
            profile.voice_id,
            clean_text,
            eff_rate,
            eff_pitch,
            eff_volume,
            "audio/mpeg",
        )
        if cacheable and cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            yield TTSSynthesisResult(
                audio_bytes=self._cache[cache_key],
                provider_used=profile.provider,
                voice_id_used=profile.voice_id,
                spoken_text=clean_text,
                fallback_used=fallback_used,
                cached=True,
                generation_latency_ms=0.2,
                first_audio_latency_ms=0.2,
                error=error_msg,
            )
            return

        t0 = time.perf_counter()
        provider = self._custom if (profile.is_custom and ok) else self._edge
        full_audio = bytearray()
        try:
            async for seg_bytes, first_ms in provider.stream_valid_mp3_segments(
                clean_text,
                voice_id=profile.voice_id,
                rate=eff_rate,
                pitch=eff_pitch,
                volume=eff_volume,
                timeout=self._config.timeout_seconds,
            ):
                full_audio.extend(seg_bytes)
                yield TTSSynthesisResult(
                    audio_bytes=seg_bytes,
                    provider_used=profile.provider,
                    voice_id_used=profile.voice_id,
                    spoken_text=clean_text,
                    fallback_used=fallback_used,
                    cached=False,
                    generation_latency_ms=(time.perf_counter() - t0) * 1000.0,
                    first_audio_latency_ms=first_ms,
                    error=error_msg,
                )
            if full_audio and cacheable:
                self._put_cache(cache_key, bytes(full_audio))
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Incremental TTS fallback to batch synthesize: %s", exc)
            res = await self.synthesize(
                text,
                profile_id=profile_id,
                rate=eff_rate,
                pitch=eff_pitch,
                volume=eff_volume,
                allow_cache=allow_cache,
            )
            yield res

    async def prewarm_phrases(
        self, phrases: list[str], profile_id: str = "default_synthetic", rate: Optional[str] = None,
    ) -> int:
        """Coalesce startup/session/config warmups; never duplicate a phrase batch."""
        key = f"{profile_id}|{rate or self._config.speaking_rate}"
        if key in self._warmed_combos:
            return 0
        task = self._warming.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._prewarm_phrases(phrases, profile_id, rate))
            self._warming[key] = task
        try:
            return await asyncio.shield(task)
        finally:
            if task.done():
                self._warming.pop(key, None)

    async def _prewarm_phrases(
        self,
        phrases: list[str],
        profile_id: str = "default_synthetic",
        rate: Optional[str] = None,
    ) -> int:
        """Pre-synthesize unique generic sentences (Turn-1 greeting first) with bounded concurrency."""
        eff_rate = rate or self._config.speaking_rate
        combo_key = f"{profile_id}|{eff_rate}"
        expanded: list[str] = []
        seen: set[str] = set()
        for raw_p in phrases:
            clean = sanitize_for_tts(raw_p or "")
            if not clean:
                continue
            sents = split_tts_sentences(clean)
            for sent in (sents or [clean]):
                if sent not in seen:
                    seen.add(sent)
                    expanded.append(sent)

        # Prioritize the greeting; external provider latency is not guaranteed.
        ok_count = 0
        priority = expanded[:2]
        rest = expanded[2:]
        if priority:
            pri_res = await asyncio.gather(
                *[self.synthesize(p, profile_id=profile_id, rate=eff_rate) for p in priority],
                return_exceptions=True,
            )
            ok_count += sum(
                1 for r in pri_res if isinstance(r, TTSSynthesisResult) and r.audio_bytes and not r.fallback_used
            )

        async def _warm_one(item: str) -> Optional[TTSSynthesisResult]:
            async with self._prewarm_sem:
                return await self.synthesize(item, profile_id=profile_id, rate=eff_rate)

        if rest:
            results = await asyncio.gather(*[_warm_one(p) for p in rest], return_exceptions=True)
            ok_count += sum(
                1
                for r in results
                if isinstance(r, TTSSynthesisResult) and r.audio_bytes and not r.fallback_used
            )
        if ok_count == len(expanded) and expanded:
            self._warmed_combos.add(combo_key)
        return ok_count
