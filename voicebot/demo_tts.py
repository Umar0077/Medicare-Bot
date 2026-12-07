"""Opt-in browser demo voice. No telephony composition or STT changes."""
import asyncio
import io
import time
import wave
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace

import httpx

from .config import VoiceProfile
from .tts import TTSManager, TTSSynthesisResult, format_for_tts

MODEL = 'aura-2-helena-en'
RATE = 24000


@dataclass
class DemoSynthesisResult(TTSSynthesisResult):
    first_byte_latency_ms: float | None = None


def wav(pcm):
    out = io.BytesIO()
    with wave.open(out, 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(RATE)
        stream.writeframes(pcm)
    return out.getvalue()


def demo_configuration(campaign, key, *, fallback=True):
    if not key or any(c in key for c in '\r\n\x00'):
        raise ValueError('A server-side Deepgram TTS key is required for the demo')
    tts = replace(campaign.tts, provider='deepgram', api_key=key, voice_id=MODEL,
                  model=MODEL, speaking_rate='+0%', pitch='+0Hz', volume='+0%',
                  retry_limit=0, fallback_provider='edge_tts' if fallback else 'none')
    campaign = replace(campaign, tts=tts, natural_demo=True,
        greeting_template="Hi, this is {bot_name}, your AI assistant with {company_name}. How are you today?",
        age_question='How old are you?',
        transfer_consent_question='Would you like to speak with a licensed insurance agent about your options?')
    return campaign, {'default_synthetic': VoiceProfile('default_synthetic', 'Helena', 'deepgram', MODEL, authorized=True)}


class HelenaTTSManager(TTSManager):
    """REST response streaming; sample-aligned WAV packets, never replay partial speech."""
    def __init__(self, config, profiles, *, client_factory=httpx.AsyncClient, fallback=None, speed=1.15):
        super().__init__(config, profiles)
        if not 0.7 <= speed <= 1.5:
            raise ValueError('Deepgram speed must be between 0.7 and 1.5')
        self.speed = speed
        self.client_factory = client_factory
        self._client = None
        self.last_failure = None
        edge_config = replace(config, provider='edge_tts', voice_id='en-US-EmmaNeural',
                              api_key='', speaking_rate='+0%', retry_limit=0)
        self.fallback = fallback or TTSManager(edge_config, {'default_synthetic':
            VoiceProfile('default_synthetic', 'Emma', 'edge_tts', 'en-US-EmmaNeural', authorized=True)})

    async def close(self):
        await super().close()
        await self.fallback.close()
        if self._client is not None:
            await self._client.aclose()

    @asynccontextmanager
    async def connection(self):
        # Reuse TLS connections across sentence chunks and concurrent prewarming.
        if self._client is None:
            self._client = self.client_factory(timeout=httpx.Timeout(self._config.timeout_seconds, connect=4))
        yield self._client

    async def synthesize_incremental(self, text, profile_id='default_synthetic', rate=None,
                                    pitch=None, volume=None, allow_cache=True):
        if profile_id != 'default_synthetic':
            raise ValueError('Only the selected demo voice is enabled')
        clean = format_for_tts(text)
        if not clean:
            return
        key = self._cache_key('deepgram', MODEL, clean, str(self.speed), 'natural', 'natural', 'pcm24')
        started = time.perf_counter()
        first_byte_ms = None
        def result(pcm, cached=False):
            elapsed = (time.perf_counter()-started)*1000
            return DemoSynthesisResult(wav(pcm), 'audio/wav', 'deepgram', MODEL, clean,
                cached=cached, generation_latency_ms=elapsed, first_audio_latency_ms=elapsed,
                first_byte_latency_ms=None if cached else first_byte_ms)
        if allow_cache and key in self._cache:
            self._cache.move_to_end(key)
            yield result(self._cache[key], True)
            return
        emitted = False
        full = bytearray()
        pending = bytearray()
        try:
            async with asyncio.timeout(self._config.timeout_seconds):
                async with self.connection() as client:
                    async with client.stream('POST', 'https://api.deepgram.com/v1/speak',
                        params={'model': MODEL, 'encoding': 'linear16', 'sample_rate': RATE, 'container': 'none', 'speed': self.speed},
                        headers={'Authorization': 'Token '+self._config.api_key}, json={'text': clean}) as response:
                        if response.status_code != 200:
                            raise RuntimeError('deepgram_tts_http_'+str(response.status_code))
                        async for chunk in response.aiter_bytes():
                            if chunk and first_byte_ms is None:
                                first_byte_ms = (time.perf_counter()-started)*1000
                            full.extend(chunk)
                            if len(full) > RATE*2*120:
                                raise ValueError('tts_audio_limit')
                            pending.extend(chunk)
                            while len(pending) >= 9600:  # 200 ms mono PCM, independent decodable segments.
                                segment = bytes(pending[:9600]); del pending[:9600]
                                emitted = True
                                yield result(segment)
                        if not full or len(full) % 2:
                            raise ValueError('empty_or_truncated_pcm')
                        if pending:
                            emitted = True
                            yield result(bytes(pending))
            if allow_cache and self._is_cacheable_generic_text(clean):
                self._put_cache(key, bytes(full))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_failure = (str(exc) if isinstance(exc, RuntimeError) and
                str(exc).startswith('deepgram_tts_http_') else type(exc).__name__)
            # No whole-utterance retry after even one segment, including connection loss.
            if emitted or self._config.fallback_provider != 'edge_tts':
                raise RuntimeError('demo_tts_failed_after_audio' if emitted else 'demo_tts_unavailable') from None
            fallback = await self.fallback.synthesize(clean, allow_cache=allow_cache, rate='+0%')
            if fallback.provider_used != 'edge_tts' or not fallback.audio_bytes:
                raise RuntimeError('demo_tts_fallback_unavailable')
            yield replace(fallback, fallback_used=True, error='Deepgram unavailable; Edge fallback')

    async def synthesize(self, text, profile_id='default_synthetic', rate=None, pitch=None,
                         volume=None, allow_cache=True):
        packets = [p async for p in self.synthesize_incremental(text, profile_id, rate, pitch, volume, allow_cache)]
        if not packets:
            return TTSSynthesisResult(b'')
        if packets[0].provider_used != 'deepgram':
            return packets[0]
        pcm = bytearray()
        for packet in packets:
            with wave.open(io.BytesIO(packet.audio_bytes), 'rb') as stream:
                pcm.extend(stream.readframes(stream.getnframes()))
        return replace(packets[0], audio_bytes=wav(pcm), generation_latency_ms=packets[-1].generation_latency_ms)
