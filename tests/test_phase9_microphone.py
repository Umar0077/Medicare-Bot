import asyncio
import json
import unittest
from unittest.mock import patch
import numpy as np

from voicebot.smart_mic import SmartMicrophone, MicSettings, SileroVAD, AdaptiveDenoiser
from voicebot.config import STTConfig
from voicebot.stt import DeepgramStreamingClient, DeepgramFluxClient


class FixedVAD:
    p=0.0
    def reset(self): pass
    def probability(self,frame): return self.p


class GateTests(unittest.TestCase):
    def setUp(self):
        self.vad=FixedVAD(); self.mic=SmartMicrophone(vad=self.vad)
    def feed(self,p,count=1,value=100):
        self.vad.p=p
        return self.mic.process(np.full(512*count,value,dtype='<i2').tobytes(),10,10000)
    def test_silero_real_runtime_and_session_isolation(self):
        a,b=SileroVAD(),SileroVAD()
        a.probability(np.ones(512,dtype=np.float32)*.1)
        self.assertTrue(np.all(b.state==0))
        self.assertLess(b.probability(np.zeros(512,dtype=np.float32)),.1)
    def test_real_short_hello_after_sixty_seconds_of_fan_noise(self):
        from pathlib import Path
        rng=np.random.default_rng(109);n=60*16000;t=np.arange(n)/16000
        wave=np.convolve(rng.normal(0,1,n),np.ones(45)/45,mode='same')+.06*np.sin(2*np.pi*80*t)
        wave=wave/np.sqrt(np.mean(wave**2))*.035
        hello=np.load(Path(__file__).parent/'fixtures/phase9_hello.npy')
        mic=SmartMicrophone();events=[]
        audio=np.concatenate((wave,hello,np.zeros(16000)))
        for i in range(0,len(audio),512):
            events.extend(mic.process(np.clip(audio[i:i+512]*32768,-32768,32767).astype('<i2').tobytes()))
            if i+512<60*16000:self.assertFalse(events)
        self.assertEqual(sum(e.kind=='start' for e in events),1)
        self.assertEqual(sum(e.kind=='end' for e in events),1)
        self.assertGreater(mic.context_refreshes,0)
    def test_minimum_duration_preroll_and_single_finalization(self):
        self.feed(0,10)
        self.assertEqual(self.feed(.9,3),[])
        actions=self.feed(.9)
        self.assertEqual(sum(a.kind=='start' for a in actions),1)
        self.assertEqual(sum(len(a.pcm) for a in actions),10*1024)
        self.assertEqual(self.mic.bytes_blocked,4*1024)
        tail=self.feed(0,13)
        self.assertEqual(sum(a.kind=='end' for a in tail),1)
        self.assertEqual([a.pcm for a in tail if a.kind=='audio'][2:], [bytes(1024)]*11)
        self.assertEqual(self.feed(0,50),[])
    def test_quiet_speech_not_energy_rejected(self):
        self.assertTrue(any(a.kind=='start' for a in self.feed(.95,4,value=1)))
    def test_loud_noise_does_not_open_gate_or_extend_speech(self):
        self.assertEqual(self.feed(.05,100,value=12000),[])
        self.feed(.95,4)
        self.assertTrue(any(a.kind=='end' for a in self.feed(.05,13,value=12000)))
    def test_noise_floor_freezes_during_speech(self):
        self.feed(.01,10,value=100); old=self.mic.noise_floor
        self.feed(.95,100,value=6000)
        self.assertEqual(old,self.mic.noise_floor)
    def test_hysteresis_and_long_utterance(self):
        self.feed(.95,4)
        self.assertFalse(any(a.kind=='end' for a in self.feed(.4,1000)))
        self.assertTrue(self.mic.open)
    def test_short_pause_does_not_split(self):
        self.feed(.95,4); self.feed(0,7)
        self.assertFalse(any(a.kind=='start' for a in self.feed(.95,4)))
        self.assertEqual(self.mic.utterance_id,1)
    def test_reset_and_new_utterance_never_reuse_preroll(self):
        self.feed(.95,4,value=111); self.feed(0,13)
        old=self.mic.epoch
        actions=self.feed(.95,4,value=222)
        self.assertTrue(all(a.pcm==np.full(512,222,dtype='<i2').tobytes() for a in actions if a.kind=='audio'))
        self.assertEqual(self.mic.utterance_id,2)
        self.mic.reset(); self.assertGreater(self.mic.epoch,old); self.assertFalse(self.mic.open)
    def test_echo_and_mute_drop_capture(self):
        self.feed(.95,4)
        self.assertEqual(self.mic.process(bytes(2048),blocked=True),[])
        self.assertFalse(self.mic.open); self.assertFalse(self.mic.pre_roll)
    def test_duplex_requires_longer_stronger_evidence(self):
        self.vad.p=.85
        self.assertEqual(self.mic.process(bytes(1024*8),playback=True),[])
        self.vad.p=.95
        self.assertEqual(self.mic.process(bytes(1024*7),playback=True),[])
        self.assertTrue(any(a.kind=='start' for a in self.mic.process(bytes(1024),playback=True)))
    def test_ptt_release_finalizes_once(self):
        self.mic.settings=MicSettings(neural=False,push_to_talk=True)
        self.mic.process(bytes(4096),ptt_pressed=True)
        self.assertEqual([a.kind for a in self.mic.process(bytes(1024))],['audio','end'])
        self.assertEqual(self.mic.process(bytes(1024)),[])
    def test_neural_disabled_never_falls_back_to_volume(self):
        self.mic.settings.neural=False
        self.assertEqual(self.feed(.95,10,value=20000),[])
    def test_arbitrary_packet_boundaries(self):
        self.vad.p=.95
        self.assertEqual(self.mic.process(bytes(100)),[])
        actions=self.mic.process(bytes(3996))
        self.assertEqual(sum(len(a.pcm) for a in actions),4096)
    def test_denoiser_attenuates_stationary_noise_and_stays_finite(self):
        d=AdaptiveDenoiser(); frame=np.random.default_rng(7).normal(0,.03,512).astype(np.float32)
        for _ in range(30): out=d.process(frame,True)
        self.assertLess(np.mean(out*out),np.mean(frame*frame)*.5)
        saved=d.noise.copy(); d.process(frame*5,False)
        np.testing.assert_equal(saved,d.noise)
        self.assertTrue(np.isfinite(out).all())


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_word_new_timestamps_is_not_duplicate(self):
        rows=[]
        async def result(r): rows.append(r)
        d=DeepgramStreamingClient('synthetic',STTConfig(),result,result)
        for first,last in ((0,.3),(.6,.9)):
            d._segment_buffer=['yes']; d._word_start=first;d._word_end=last
            await d._flush_accumulated_segments()
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r.meaningful and not r.is_duplicate for r in rows))
        await d._flush_accumulated_segments(); self.assertEqual(len(rows),2)
    async def test_provider_specific_finalize(self):
        class Wire:
            def __init__(self): self.sent=[]
            async def send(self,msg): self.sent.append(json.loads(msg) if isinstance(msg,str) else msg)
        async def noop(r): pass
        for cls,expected in ((DeepgramStreamingClient,'Finalize'),(DeepgramFluxClient,'ForceEndTurn')):
            d=cls('synthetic',STTConfig(),noop,noop); d._ws=Wire();d.connected=True
            await d.finalize(); self.assertEqual(d._ws.sent,[{'type':expected}])
            await d.send_audio(bytes(1024))
            self.assertEqual(d.audio_bytes_sent,1024)
            class FailedWire:
                async def send(self,msg): raise OSError('synthetic send failure')
            d._ws=FailedWire()
            await d.send_audio(bytes(1024))
            self.assertEqual(d.audio_bytes_sent,1024)
    async def test_nova_keepalive_is_text_and_does_not_forward_noise(self):
        sent=[]
        async def noop(r): pass
        d=DeepgramStreamingClient('synthetic',STTConfig(),noop,noop)
        class Wire:
            async def send(self,msg): sent.append(msg);d.connected=False
        d._ws=Wire();d.connected=True;d._last_send_ts=0
        async def immediate(_): pass
        with patch('voicebot.stt.asyncio.sleep',immediate): await d._keepalive_loop()
        self.assertEqual(sent,[json.dumps({'type':'KeepAlive'})])


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import main
        from test_phase8_realtime import Socket, FakeDG, FakeTTS
        from voicebot.config import CampaignConfig, CampaignStore
        from voicebot.state_machine import ConversationEngine
        self.main=main; self.dg=[]; self.vad=FixedVAD()
        self.microphone=SmartMicrophone(vad=self.vad)
        class RecordingDG(FakeDG):
            async def send_audio(inner,chunk,*args):
                inner.audio_count+=1;inner.wire.append(('audio',chunk))
            async def finalize(inner): inner.wire.append(('finalize',None))
        def factory(*a,**kw):
            d=RecordingDG(*a,**kw);d.wire=[];self.dg.append(d);return d
        cfg=CampaignConfig(stt=STTConfig(deepgram_api_key='synthetic',strict_deepgram=True))
        self.patches=[patch.object(main,'campaign_store',CampaignStore(cfg)),
                      patch.object(main,'engine',ConversationEngine()),patch.object(main,'tts_manager',FakeTTS()),
                      patch.object(main,'create_deepgram_client',factory),
                      patch.object(main,'SmartMicrophone',lambda *a:self.microphone)]
        for p in self.patches:p.start()
        self.ws=Socket();self.task=asyncio.create_task(main.websocket_endpoint(self.ws,'phase9_unit'))
        await self.wait(lambda:self.dg and self.dg[-1].connected)
        await self.ws.send({'type':'smart_mic','enabled':True,'reset':True})
        await asyncio.sleep(.03)
    async def asyncTearDown(self):
        self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
        for p in reversed(self.patches):p.stop()
    async def wait(self,predicate):
        async with asyncio.timeout(3):
            while not predicate():
                if self.task.done():self.task.result()
                await asyncio.sleep(.005)
    async def audio(self,p,count):
        self.vad.p=p;previous=self.microphone.frames
        await self.ws.incoming.put({'bytes':np.full(512*count,100,dtype='<i2').tobytes()})
        await self.wait(lambda:self.microphone.frames>=previous+count)
        await asyncio.sleep(.02)
    async def test_noise_never_reaches_provider_or_conversation(self):
        await self.audio(.01,200)
        self.assertFalse(self.dg[-1].wire)
        self.assertFalse(any(e.get('type')=='transcript' for e in self.ws.events))
    async def test_tail_precedes_one_finalize(self):
        await self.audio(.95,4);await self.audio(.01,13);await self.audio(.01,20)
        wire=self.dg[-1].wire
        self.assertEqual(sum(k=='finalize' for k,v in wire),1)
        self.assertEqual(wire[-1][0],'finalize')
        self.assertEqual(wire[-2],('audio',bytes(1024)))
    async def test_explicit_mute_discards_capture_and_unmute_resets(self):
        await self.audio(.95,4)
        await self.ws.send({'type':'smart_mic','enabled':True,'muted':True,'reset':True})
        await asyncio.sleep(.03);count=len(self.dg[-1].wire)
        await self.ws.incoming.put({'bytes':bytes(1024*10)})
        await asyncio.sleep(.05);self.assertEqual(len(self.dg[-1].wire),count)
        self.assertEqual(self.dg[-1].wire[-1][0],'finalize')
        await self.ws.send({'type':'smart_mic','enabled':True,'muted':False,'reset':True})
        await asyncio.sleep(.02);await self.audio(.95,4)
        self.assertEqual(self.microphone.utterance_id,2)
    async def test_final_after_gate_closed_is_accepted(self):
        await self.audio(.95,4);await self.audio(.01,13)
        await self.dg[-1].emit('Hello')
        await self.wait(lambda:any(e.get('speaker')=='bot' for e in self.ws.events))
        self.assertEqual(sum(e.get('speaker')=='user' for e in self.ws.events),1)
    async def test_incomplete_fragment_waits_for_delayed_new_final(self):
        await self.audio(.95,4);await self.audio(.01,13)
        await self.dg[-1].emit('I have.')
        await asyncio.sleep(.5)
        await self.audio(.95,20);await self.audio(.01,13)
        await asyncio.sleep(1.3)
        self.assertFalse(any(e.get('speaker')=='bot' for e in self.ws.events))
        await self.dg[-1].emit('Medicare Part A and Part B.')
        await self.wait(lambda:any(e.get('speaker')=='bot' for e in self.ws.events))
        users=[e['text'] for e in self.ws.events if e.get('speaker')=='user']
        self.assertEqual(users,['I have. Medicare Part A and Part B.'])
    async def test_optout_does_not_wait_for_gate_final_budget(self):
        await self.audio(.95,4);await self.audio(.01,13)
        await self.dg[-1].emit('Do not call me again')
        await self.wait(lambda:any(e.get('final_outcome')=='DO_NOT_CALL' for e in self.ws.events))
    async def test_session_reset_discards_candidate_audio(self):
        await self.audio(.95,3)
        self.assertFalse(self.dg[-1].wire)
        await self.ws.send({'type':'control','action':'reset'})
        await asyncio.sleep(.04)
        await self.audio(.95,3)
        self.assertFalse(self.dg[-1].wire)

if __name__=='__main__': unittest.main()
