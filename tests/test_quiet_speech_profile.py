import unittest
import asyncio
from unittest.mock import patch
from dataclasses import replace
import numpy as np
from voicebot.smart_mic import SmartMicrophone, SileroVAD, pipeline_settings
from scripts.benchmark_quiet_speech import cases, evaluate


class VAD:
    def __init__(self,p=.95):self.p=p;self.inputs=[]
    def probability(self,x):self.inputs.append(x.copy());return self.p
    def reset(self):pass


class QuietSpeechProfileTests(unittest.TestCase):
    def test_profiles_are_independent_and_stable_ignores_experimental_options(self):
        quiet=pipeline_settings('quiet_speech',threshold=.4,neural=False,enhancement='gtcrn')
        stable=pipeline_settings('phase9',**{k:v for k,v in vars(quiet).items() if k!='pipeline'})
        self.assertEqual(vars(stable),vars(pipeline_settings()))
        self.assertEqual((quiet.threshold,quiet.end_threshold,quiet.minimum_speech_ms,quiet.pre_roll_ms,quiet.trailing_ms),(.7,.35,128,448,416))
        self.assertEqual((quiet.vad_gain_cap,quiet.output_gain_cap,quiet.continuous_pcm),(8,8,True))
        self.assertTrue(quiet.neural);self.assertEqual(quiet.enhancement,'none')
        quiet.pre_roll_ms=1000
        self.assertEqual(pipeline_settings('quiet_speech').pre_roll_ms,448)

    def test_gain_is_bounded_and_continuity_keeps_resumed_audio(self):
        vad=VAD();mic=SmartMicrophone(pipeline_settings('quiet_speech'),vad=vad)
        pcm=np.full(512,100,dtype='<i2').tobytes()
        for _ in range(3):self.assertEqual(mic.process(pcm),[])
        opened=mic.process(pcm)
        self.assertEqual(sum(a.kind=='start' for a in opened),1)
        self.assertTrue(all(a.pcm==np.full(512,655,dtype='<i2').tobytes() for a in opened if a.kind=='audio'))
        self.assertLessEqual(float(np.max(vad.inputs[0])),100/32768*8)
        vad.p=0
        for _ in range(12):
            actions=mic.process(pcm)
            self.assertTrue(all(any(a.pcm) for a in actions if a.kind=='audio'))
            self.assertFalse(any(a.kind=='end' for a in actions))
        self.assertTrue(any(a.kind=='end' for a in mic.process(pcm)))

    def test_echo_reset_and_new_session_do_not_reuse_audio_or_gain(self):
        vad=VAD();mic=SmartMicrophone(pipeline_settings('quiet_speech'),vad=vad)
        mic.process(np.full(2048,100,dtype='<i2').tobytes())
        self.assertEqual(mic.process(bytes(1024),blocked=True),[])
        self.assertFalse(mic.pre_roll);self.assertFalse(mic.open)
        stable=SmartMicrophone(pipeline_settings(),vad=VAD())
        actions=stable.process(np.full(2048,200,dtype='<i2').tobytes())
        self.assertTrue(all(a.pcm==np.full(512,200,dtype='<i2').tobytes() for a in actions if a.kind=='audio'))
        self.assertEqual(stable.snapshot()['output_gain_cap'],1)

    def test_silero_evidence_and_duplex_confirmation_are_still_required(self):
        vad=VAD(.05);mic=SmartMicrophone(pipeline_settings('quiet_speech'),vad=vad)
        self.assertEqual(mic.process(np.full(512*100,20000,dtype='<i2').tobytes()),[])
        vad.p=.85
        self.assertEqual(mic.process(bytes(512*2*10),playback=True),[])
        vad.p=.95
        self.assertEqual(mic.process(bytes(512*2*7),playback=True),[])
        self.assertTrue(any(a.kind=='start' for a in mic.process(bytes(1024),playback=True)))

    def test_runtime_matches_accepted_offline_candidate_on_representative_fixtures(self):
        selected={'very_slow_0.003','slow_0.01','pause_0.25_0.01','office_0.03','echo_blocked'}
        def runtime(settings,*,vad):
            return SmartMicrophone(pipeline_settings('quiet_speech'),vad=SileroVAD())
        for case in cases():
            if case[0] not in selected:continue
            with self.subTest(case=case[0]):
                expected=evaluate(case,'candidate',gain_cap=8,overrides={'pre_roll_ms':448},preserve_pcm=True,output_gain_cap=8)
                actual=evaluate(case,'runtime',mic_factory=runtime)
                for key in ('events','clipping','forwarded_bytes','first_forwarded_ms','end_delay_ms'):
                    self.assertEqual(actual[key],expected[key],key)


class QuietSpeechEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import test_phase9_microphone as helpers
        self.h=helpers.EndpointTests(methodName='runTest')
        await self.h.asyncSetUp()

    async def asyncTearDown(self):
        await self.h.asyncTearDown()

    async def test_browser_profile_applied_before_config_and_locked_during_session(self):
        await self.h.ws.send({'type':'smart_mic','pipeline':'quiet_speech','neural':False,'calibrate':True})
        await asyncio.sleep(.03)
        await self.h.audio(.95,4)
        self.assertEqual(self.h.microphone.settings.pipeline,'quiet_speech')
        self.assertEqual(self.h.microphone.pre_roll.maxlen,14)
        self.assertTrue(self.h.microphone.settings.neural)
        self.assertFalse(self.h.microphone.quality.active)
        await self.h.ws.send({'type':'config','initiationMode':'user_first'})
        await self.h.ws.send({'type':'smart_mic','pipeline':'phase9'})
        await self.h.wait(lambda:any(e.get('type')=='error' and 'End the session' in e.get('message','') for e in self.h.ws.events))
        self.assertEqual(self.h.microphone.settings.pipeline,'quiet_speech')

    async def test_unsupported_transport_rejects_profile_and_keeps_stable(self):
        from voicebot.browser_transport import BrowserTransport
        with patch.object(BrowserTransport,'supports_quiet_speech',False):
            await self.h.ws.send({'type':'smart_mic','pipeline':'quiet_speech'})
            await self.h.wait(lambda:any(e.get('type')=='error' and 'only in the browser' in e.get('message','') for e in self.h.ws.events))
        await self.h.audio(.95,4)
        self.assertEqual(self.h.microphone.settings.pipeline,'phase9')
        self.assertEqual(self.h.microphone.settings.output_gain_cap,1)
