"""Timing/ownership regressions using the real async endpoint and controlled providers."""
import asyncio
import json
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import main
from voicebot.config import CampaignConfig, CampaignStore, STTConfig, TTSConfig, VoiceProfile
from voicebot.models import ConversationState, CustomerIntent, SessionContext
from voicebot.nlu import detect_global_intent
from voicebot.state_machine import ConversationEngine
from voicebot.stt import DeepgramStreamingClient, STTResult, DeepgramHandshakeDiagnostics
from voicebot.tts import TTSManager, TTSProvider, TTSSynthesisResult, build_local_fallback_wav
from voicebot.turn_completion import assess_utterance_completeness


class Socket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.events = []
    async def accept(self): pass
    async def close(self): pass
    async def receive(self): return await self.incoming.get()
    async def send_text(self, message): self.events.append(json.loads(message))
    async def send_bytes(self, message): self.events.append({"type":"audio", "data":message})
    async def send(self, value):
        await self.incoming.put({"text":json.dumps(value) if isinstance(value,dict) else value})


class FakeDG:
    def __init__(self, key, config, on_result, on_error):
        self._config=config
        self.result=on_result
        self.error=on_error
        self.connected=False
        self.last_diagnostics=DeepgramHandshakeDiagnostics()
        self.audio_count=0
    async def connect(self):
        await asyncio.sleep(.02)
        self.connected=True
        return True
    async def close(self): self.connected=False
    def reset_turn_buffers(self): pass
    async def send_audio(self, chunk, received=None, browser_ms=None):
        self.audio_count+=1
    async def emit(self, text, final=True):
        await self.result(STTResult(text=text if final else '', partial='' if final else text,
            is_final=final, meaningful=final, speech_detected=not final,
            speech_end_mono=time.monotonic()-.4, utterance_duration_ms=300))


class FakeTTS:
    def __init__(self):
        self.delay=.12
        self.calls=[]
        self.cancelled=0
    def is_profile_warmed(self,*args): return True
    async def prewarm_phrases(self,*args,**kwargs): return 0
    async def synthesize(self,text,**kwargs):
        await asyncio.sleep(self.delay)
        return TTSSynthesisResult(audio_bytes=build_local_fallback_wav(), spoken_text=text)
    async def synthesize_incremental(self,text,**kwargs):
        self.calls.append(text)
        try:
            await asyncio.sleep(self.delay)
            yield TTSSynthesisResult(audio_bytes=build_local_fallback_wav(), spoken_text=text)
        except asyncio.CancelledError:
            self.cancelled+=1
            raise


class RealtimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dg=[]
        def create(*args,**kwargs):
            d=FakeDG(*args,**kwargs); self.dg.append(d); return d
        cfg=CampaignConfig(stt=STTConfig(deepgram_api_key='synthetic',strict_deepgram=True,
            session_timeout_seconds=.3 if self._testMethodName=='test_idle_timeout' else 600))
        self.tts=FakeTTS()
        self.patches=[patch.object(main,'campaign_store',CampaignStore(cfg)),
            patch.object(main,'engine',ConversationEngine()),patch.object(main,'tts_manager',self.tts),
            patch.object(main,'create_deepgram_client',create)]
        for p in self.patches: p.start()
        self.ws=Socket()
        self.task=asyncio.create_task(main.websocket_endpoint(self.ws,'phase8_synthetic'))
        await self.wait(lambda: self.dg and self.dg[-1].connected)
    async def asyncTearDown(self):
        await self.ws.incoming.put({"type":"websocket.disconnect"})
        self.task.cancel()
        await asyncio.gather(self.task,return_exceptions=True)
        for p in reversed(self.patches): p.stop()
    async def wait(self,predicate,timeout=2):
        async with asyncio.timeout(timeout):
            while not predicate():
                if self.task.done():
                    self.task.result()
                await asyncio.sleep(.005)
    def state(self):
        return [e for e in self.ws.events if e.get('type')=='state'][-1]
    def bots(self):
        return [e['text'] for e in self.ws.events if e.get('speaker')=='bot']

    async def test_user_first_silent(self):
        await asyncio.sleep(.05)
        self.assertFalse(self.bots())

    async def test_idle_timeout(self):
        await self.wait(lambda:any(e.get('final_outcome')=='NO_RESPONSE' for e in self.ws.events))
        self.assertFalse(self.bots())

    async def test_identity_does_not_erase_confirmed_coverage(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('action')=='audio_end' for e in self.ws.events))
        await self.ws.send({'type':'playback_done','generation_id':self.state()['generation_id']})
        await asyncio.sleep(.02)
        self.ws.events.clear()
        await self.dg[-1].emit('I have Medicare Part A')
        await self.wait(lambda:len(self.tts.calls)>=2)
        await self.dg[-1].emit("Who's this?")
        await self.wait(lambda:bool(self.bots()))
        self.assertIn('cov=PART_A',self.state()['confirmed_fields'])
    async def test_pending_tts_does_not_block_audio(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda: self.tts.calls)
        for _ in range(8): await self.ws.incoming.put({'bytes':bytes(1600)})
        await self.wait(lambda: self.dg[-1].audio_count==8)
        self.assertFalse(self.bots())
    async def test_pending_tts_replaced_by_latest_identity(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda: self.tts.calls)
        await self.dg[-1].emit("Hello who's there",False)
        await asyncio.sleep(.025)
        await self.dg[-1].emit("Hello who's there")
        await self.wait(lambda: bool(self.bots()))
        self.assertEqual(len(self.bots()),1)
        self.assertIn('automated assistant',self.bots()[0])
        self.assertNotIn('How are you doing',self.bots()[0])
        self.assertGreater(self.tts.cancelled,0)
    async def test_final_without_interim_cancels_pending(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda: self.tts.calls)
        await self.dg[-1].emit("Who's this?")
        await self.wait(lambda: bool(self.bots()))
        self.assertEqual(len(self.bots()),1)
        self.assertNotIn('How are you doing',self.bots()[0])
    async def test_reset_cancels_pending(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda: self.tts.calls)
        await self.ws.send({'type':'control','action':'reset'})
        await asyncio.sleep(.2)
        self.assertFalse(self.bots())
        self.assertEqual(self.state()['state'],'WAITING_FOR_USER')
    async def test_no_total_latency_until_playback(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('type')=='audio' for e in self.ws.events))
        self.assertIsNone(self.state()['voice_to_voice_ms'])
    async def test_browser_duration_is_not_server_clock(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('type')=='audio' for e in self.ws.events))
        gen=self.state()['generation_id']
        await self.ws.send({'type':'playback_started','generation_id':gen,'browser_ms':9,
            'receive_to_playback_ms':123,'speech_end_to_playback_ms':1543})
        await self.wait(lambda:self.state()['voice_to_voice_ms']==1543)
    async def test_obsolete_playback_start_ignored(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('type')=='audio' for e in self.ws.events))
        await self.ws.send({'type':'playback_started','generation_id':999,'speech_end_to_playback_ms':1})
        await asyncio.sleep(.03)
        self.assertIsNone(self.state()['voice_to_voice_ms'])
    async def test_reconnect_rejects_old_provider(self):
        old=self.dg[-1]
        old.connected=False
        await old.error('synthetic disconnect')
        await self.wait(lambda:len(self.dg)==2 and self.dg[-1].connected)
        await old.emit('Hello')
        await asyncio.sleep(.15)
        self.assertFalse(self.bots())
        self.assertEqual(self.state()['stt_conn_status'],'Connected')
    async def test_same_config_does_not_reconnect(self):
        await self.ws.send({'type':'config','sampleRate':16000,'sttProvider':'deepgram','sttModel':'nova-3','endpointingMs':650,'strictDeepgram':True})
        await asyncio.sleep(.05)
        self.assertEqual(len(self.dg),1)
    async def test_long_continuation_keeps_listening(self):
        await self.dg[-1].emit('I have')
        await asyncio.sleep(.1)
        self.assertFalse(self.bots())
        await self.dg[-1].emit('Medicare Part A and Part B')
        await self.wait(lambda: bool(self.bots()))
        self.assertEqual(len(self.bots()),1)

    async def test_continuation_timer_waits_for_pcm_without_interims(self):
        await self.dg[-1].emit('I have')
        voiced=(1000).to_bytes(2,'little',signed=True)*800
        for _ in range(38):
            await self.ws.incoming.put({'bytes':voiced})
            await asyncio.sleep(.05)
        self.assertFalse(self.bots(), 'Timer expired during meaningful PCM before delayed STT interim')
        await self.dg[-1].emit('Medicare Part A and Part B')
        await self.wait(lambda:bool(self.bots()))
        self.assertEqual(len(self.bots()),1)
    async def test_stop_during_pending_tts(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:self.tts.calls)
        await self.dg[-1].emit('Stop calling me')
        await self.wait(lambda:bool(self.bots()))
        self.assertEqual(self.state()['final_outcome'],'DO_NOT_CALL')

    async def test_dispatched_but_not_playing_can_be_cancelled(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('type')=='audio' for e in self.ws.events))
        await self.dg[-1].emit("Who's this?",False)
        await self.wait(lambda:any(e.get('action')=='stop_playback' for e in self.ws.events))
        await self.dg[-1].emit("Who's this?")
        await self.wait(lambda:len(self.bots())>=2)
        self.assertIn('automated assistant',self.bots()[-1])

    async def test_obsolete_completion_does_not_end_playback(self):
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('action')=='audio_end' for e in self.ws.events))
        await self.ws.send({'type':'playback_done','generation_id':999})
        await asyncio.sleep(.03)
        self.assertFalse(any(e.get('action')=='listening' for e in self.ws.events[3:]))

    async def test_queue_backlog_is_bounded(self):
        async def slow_send(*args): await asyncio.sleep(.2)
        self.dg[-1].send_audio=slow_send
        for _ in range(125): await self.ws.incoming.put({'bytes':bytes(1600)})
        await asyncio.sleep(.05)
        await self.ws.send({'type':'control','diagnosticsMode':True})
        await self.wait(lambda:self.state()['audio_dropped']>0)
        self.assertLessEqual(self.state()['queue_size'],100)

    async def test_recovery_attempts_are_bounded_and_strict(self):
        for _ in range(3):
            old=self.dg[-1];old.connected=False
            await old.error('synthetic timeout')
            if len(self.dg)<3:
                await self.wait(lambda:self.dg[-1] is not old and self.dg[-1].connected)
        await asyncio.sleep(.1)
        self.assertEqual(len(self.dg),3)
        self.assertEqual(self.state()['stt_provider'],'none')


class ParserTimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_word_timing_replaces_stale_vad(self):
        results=[]
        async def result(r): results.append(r)
        async def error(e): pass
        d=DeepgramStreamingClient('synthetic',STTConfig(),result,error)
        now=time.monotonic()
        d._audio_clock.append((1.0,now-.5,1.0))
        d._word_timing([{'start':.1,'end':.4}])
        d._speech_onset_ts=now-7.61
        d._last_voiced_send_ts=now-.298
        d._segment_buffer=['Hello']
        await d._flush_accumulated_segments()
        self.assertAlmostEqual(results[0].utterance_duration_ms,300)
        self.assertGreater(results[0].endpointing_latency_ms,1090)
    async def test_no_word_timing_means_unknown_not_stale(self):
        rows=[]
        async def result(r): rows.append(r)
        d=DeepgramStreamingClient('test',STTConfig(),result,result)
        d._speech_onset_ts=time.monotonic()-7.61
        d._segment_buffer=['Hello']
        await d._flush_accumulated_segments()
        self.assertEqual(rows[0].utterance_duration_ms,0)
        self.assertIsNone(rows[0].speech_end_mono)
    async def test_success_resets_technical_retry_count(self):
        cfg=CampaignConfig(); ctx=SessionContext(campaign_snapshot=cfg)
        eng=ConversationEngine(); eng.start_session(ctx,cfg)
        await eng.handle_turn(ctx,'Hello')
        await eng.handle_turn(ctx,"I can't hear you")
        await eng.handle_turn(ctx,"Yes, go ahead")
        self.assertEqual(ctx.technical_retry_count,0)

    async def test_browser_sample_mapping_has_no_cross_clock_subtraction(self):
        async def noop(value): pass
        d=DeepgramStreamingClient('test',STTConfig(),noop,noop)
        d._browser_audio_clock.append((1.0,2500.0,.1))
        self.assertAlmostEqual(d._browser_word_end(.95),2450)
        self.assertIsNone(d._browser_word_end(2))

    async def test_duplicate_trailing_end_does_not_emit_again(self):
        rows=[]
        async def result(r): rows.append(r)
        d=DeepgramStreamingClient('test',STTConfig(),result,result)
        d._segment_buffer=['Hello']
        await d._flush_accumulated_segments()
        await asyncio.sleep(.02)
        await d._flush_accumulated_segments()
        self.assertEqual(len(rows),1)

    async def test_cold_and_warm_generic_tts(self):
        class Synthetic(TTSProvider):
            calls=0
            async def synthesize(self,*args,**kwargs):
                self.calls+=1
                await asyncio.sleep(.02)
                return build_local_fallback_wav(),20
        provider=Synthetic()
        manager=TTSManager(TTSConfig(),{'default_synthetic':VoiceProfile('default_synthetic','Emma','edge_tts','en-US-EmmaNeural')},edge_provider=provider)
        cold=await manager.synthesize('Hello there.')
        warm=await manager.synthesize('Hello there.')
        self.assertFalse(cold.cached)
        self.assertTrue(warm.cached)
        self.assertEqual(provider.calls,1)

    async def test_concurrent_prewarm_is_coalesced(self):
        class Synthetic(TTSProvider):
            calls=0
            async def synthesize(self,*args,**kwargs):
                self.calls+=1
                await asyncio.sleep(.02)
                return build_local_fallback_wav(),20
        provider=Synthetic()
        manager=TTSManager(TTSConfig(),{'default_synthetic':VoiceProfile('default_synthetic','Emma','edge_tts','en-US-EmmaNeural')},edge_provider=provider)
        await asyncio.gather(*(manager.prewarm_phrases(['Hello there.']) for _ in range(4)))
        self.assertEqual(provider.calls,1)


def short_case(phrase):
    async def test(self):
        await asyncio.sleep(0)
        self.assertEqual(assess_utterance_completeness(phrase,ConversationState.MEDICARE_QUESTION).continuation_window_ms,0)
    return test
for index, phrase in enumerate(['Hello.','Hi.','Yes.','No.','Okay.','Sure.','Both.','Neither.','Part A.','Part B.']):
    setattr(ParserTimingTests,f'test_short_{index:02d}',short_case(phrase))

def recovery_case(phrase,intent):
    async def test(self):
        cfg=CampaignConfig();ctx=SessionContext(campaign_snapshot=cfg);eng=ConversationEngine()
        eng.start_session(ctx,cfg);await eng.handle_turn(ctx,'Hello')
        result=await eng.handle_turn(ctx,phrase)
        self.assertEqual(result.detected_intent,intent)
        self.assertEqual(ctx.clarification_count,0)
        self.assertIsNone(ctx.final_outcome)
        self.assertFalse(ctx.permission_to_continue)
    return test
for index,(phrase,intent) in enumerate([
    ("Hello. Who's this? What?",CustomerIntent.IDENTITY_QUESTION),
    ('Who’s this?',CustomerIntent.IDENTITY_QUESTION),('Who is speaking?',CustomerIntent.IDENTITY_QUESTION),
    ('Are you a robot?',CustomerIntent.IDENTITY_QUESTION),('What is this about?',CustomerIntent.PURPOSE_QUESTION),
    ("I can't hear you",CustomerIntent.CANNOT_HEAR),('Speak louder',CustomerIntent.AUDIO_TOO_QUIET),
    ('Speak slower',CustomerIntent.SPEAK_SLOWER),('Your voice is breaking up',CustomerIntent.SPEAK_CLEARER),
    ('Can you say that again?',CustomerIntent.REPEAT_REQUEST),('Are you there?',CustomerIntent.CONNECTION_CONFUSION),
    ('Unclear transcription.',CustomerIntent.UNRECOGNIZED_AUDIO)]):
    setattr(ParserTimingTests,f'test_recovery_{index:02d}',recovery_case(phrase,intent))


def delayed_greeting_case(gap):
    async def test(self):
        self.tts.delay=gap+.15
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:self.tts.calls)
        await asyncio.sleep(gap)
        await self.dg[-1].emit("Hello, who's there?")
        self.tts.delay=.01
        await self.wait(lambda:bool(self.bots()),timeout=3)
        self.assertEqual(len(self.bots()),1)
        self.assertNotIn('How are you doing',self.bots()[0])
    return test
for gap in (.5,1,2,3,4):
    setattr(RealtimeTests,f'test_repeated_greeting_after_{int(gap*1000)}ms',delayed_greeting_case(gap))
