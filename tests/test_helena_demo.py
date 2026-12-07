import asyncio
import io
import unittest
import wave
from unittest.mock import AsyncMock
import httpx
from voicebot.config import CampaignConfig
from voicebot.demo_tts import demo_configuration, HelenaTTSManager
from voicebot.tts import TTSSynthesisResult


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks, error=None): self.chunks, self.error, self.closed = chunks, error, False
    async def __aiter__(self):
        for chunk in self.chunks: yield chunk
        if self.error: raise self.error
    async def aclose(self): self.closed = True


class HelenaTests(unittest.IsolatedAsyncioTestCase):
    def manager(self, stream=None, status=200, fallback=True):
        self.requests=[]
        def handler(request):
            self.requests.append(request)
            return httpx.Response(status, stream=stream or Stream([b'\0'*12000]))
        cfg, profiles=demo_configuration(CampaignConfig(), 'fictional-key', fallback=fallback)
        self.edge=AsyncMock()
        self.edge.synthesize.return_value=TTSSynthesisResult(b'fake-mp3', provider_used='edge_tts', voice_id_used='en-US-EmmaNeural')
        return HelenaTTSManager(cfg.tts, profiles,
            client_factory=lambda **kw:httpx.AsyncClient(transport=httpx.MockTransport(handler), **kw), fallback=self.edge)

    async def test_stream_encoding_and_cache(self):
        manager=self.manager(Stream([b'\0'*3,b'\0'*11997]))
        packets=[p async for p in manager.synthesize_incremental('Hello, fictional participant.')]
        self.assertEqual(len(packets),2)
        self.assertIsNotNone(packets[0].first_byte_latency_ms)
        self.assertLessEqual(packets[0].first_byte_latency_ms, packets[0].first_audio_latency_ms)
        frames=0
        for p in packets:
            with wave.open(io.BytesIO(p.audio_bytes)) as wav:
                self.assertEqual((wav.getframerate(),wav.getnchannels(),wav.getsampwidth()),(24000,1,2))
                frames+=wav.getnframes()
        self.assertEqual(frames,6000)
        cached=await manager.synthesize('Hello, fictional participant.')
        self.assertTrue(cached.cached)
        self.assertIsNone(cached.first_byte_latency_ms)
        self.assertEqual(len(self.requests),1)
        self.assertEqual(dict(self.requests[0].url.params),{'model':'aura-2-helena-en','encoding':'linear16','sample_rate':'24000','container':'none','speed':'1.15'})
        self.assertNotIn('rate',dict(self.requests[0].url.params))

    async def test_http_and_empty_fallback(self):
        for status,stream in [(401,None),(429,None),(500,None),(200,Stream([])),(200,Stream([b'\0']))]:
            manager=self.manager(stream,status)
            result=await manager.synthesize('Hello.')
            self.assertTrue(result.fallback_used)
            self.assertEqual(result.provider_used,'edge_tts')

    async def test_speed_bounds_and_cache_separation(self):
        cfg, profiles = demo_configuration(CampaignConfig(), 'fictional-key')
        for speed in (0.6, 1.6, float('nan')):
            with self.assertRaises(ValueError):
                HelenaTTSManager(cfg.tts, profiles, speed=speed)
        manager = self.manager()
        await manager.synthesize('Hello.')
        manager.speed = 1.0
        result = await manager.synthesize('Hello.')
        self.assertFalse(result.cached)
        self.assertEqual(len(self.requests), 2)
        await manager.close()

    async def test_no_replay_after_partial_failure(self):
        manager=self.manager(Stream([b'\0'*9600],httpx.ReadError('connection lost')))
        packets=[]
        with self.assertRaisesRegex(RuntimeError,'after_audio'):
            async for packet in manager.synthesize_incremental('Hello.'):packets.append(packet)
        self.assertEqual(len(packets),1)
        self.edge.synthesize.assert_not_awaited()
        self.assertEqual(manager.cache_size,0)

    async def test_cancel_never_falls_back(self):
        stream=Stream([],asyncio.CancelledError())
        manager=self.manager(stream)
        with self.assertRaises(asyncio.CancelledError):await manager.synthesize('Hello.')
        self.edge.synthesize.assert_not_awaited()
        self.assertTrue(stream.closed)

    async def test_fallback_can_be_disabled(self):
        manager=self.manager(status=503,fallback=False)
        with self.assertRaisesRegex(RuntimeError,'unavailable'):await manager.synthesize('Hello.')
        self.edge.synthesize.assert_not_awaited()

    async def test_delay_is_bounded(self):
        class Delayed(Stream):
            async def __aiter__(self):
                await asyncio.sleep(1)
                yield b'\0'*100
        from dataclasses import replace
        manager=self.manager(Delayed([]),fallback=False)
        manager._config=replace(manager._config,timeout_seconds=.01)
        with self.assertRaises(RuntimeError):await manager.synthesize('Hello.')

    async def test_configuration_isolation(self):
        baseline=CampaignConfig()
        cfg,profiles=demo_configuration(baseline,'fictional-key')
        self.assertEqual(baseline.tts.provider,'edge_tts')
        self.assertIs(cfg.stt,baseline.stt)
        self.assertEqual(cfg.tts.speaking_rate,'+0%')
        self.assertEqual(list(profiles),['default_synthetic'])
        self.assertEqual(cfg.format_greeting(), 'Hi, this is Lisa, your AI assistant with Low Insurance Cost Medicare. How are you today?')

    async def test_contextual_acknowledgments(self):
        from voicebot.response_generator import NaturalResponseGenerator
        from voicebot.models import SessionContext
        ctx=SessionContext(client_id='fictional')
        generator=NaturalResponseGenerator()
        first=generator.select_acknowledgment(ctx,'coverage','yes, correct')
        second=generator.select_acknowledgment(ctx,'coverage','yes, correct')
        self.assertEqual(first,'Thanks for confirming.')
        self.assertNotEqual(first,second)

    async def test_demo_repeat_keeps_disclosure_once(self):
        from voicebot.response_generator import NaturalResponseGenerator
        from voicebot.models import SessionContext, ConversationState
        cfg,_=demo_configuration(CampaignConfig(),'fictional-key')
        ctx=SessionContext(client_id='fictional',state=ConversationState.WAITING_GREETING_RESPONSE)
        ctx.introduction_delivered=True
        response=NaturalResponseGenerator().compose_repeat_reply(ctx,cfg,'please repeat')
        self.assertNotIn('automated',response)
        self.assertEqual(response.count('?'),1)

if __name__=='__main__': unittest.main()
