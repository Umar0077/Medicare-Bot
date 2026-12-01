import asyncio
import importlib.util
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from voicebot.smart_mic import SmartMicrophone, MicSettings, pipeline_settings, GateState
import test_phase9_microphone as phase9_tests
from test_phase9_microphone import FixedVAD


class StableTests(unittest.TestCase):
    def test_stable_cannot_inherit_experimental_filters(self):
        for mode in ('phase9', 'browser'):
            s=pipeline_settings(mode, enhancement='gtcrn', profile='high_noise', threshold=.95,
                                foreground_filter=True, adaptive_filter=True, denoise=True, close_talk=True)
            self.assertEqual((s.threshold,s.end_threshold,s.minimum_speech_ms,s.pre_roll_ms,s.trailing_ms),(.7,.35,128,300,416))
            self.assertEqual(s.enhancement,'none')
            self.assertFalse(s.foreground_filter or s.adaptive_filter or s.denoise or s.close_talk)
            v=FixedVAD();v.p=.95;m=SmartMicrophone(s,v);m.quality.reference_speech=10000
            with patch('voicebot.audio_enhancement.GTCRNEnhancer',side_effect=AssertionError('experimental loaded')):
                actions=m.process(np.ones(512*4,dtype='<i2').tobytes())
            self.assertTrue(m.open);self.assertTrue(any(a.kind=='start' for a in actions))
            self.assertEqual(m.foreground_rejected_frames,0)

    def test_foreground_regression_is_reproducible_without_denoising(self):
        v=FixedVAD();v.p=.95
        m=SmartMicrophone(MicSettings(foreground_filter=True),v)
        m.quality.reference_speech=2000
        m.process(np.full(512*12,100,dtype='<i2').tobytes())
        self.assertFalse(m.open);self.assertEqual(m.foreground_rejected_frames,12)
        self.assertEqual(m.last_rejection,'calibrated_foreground_level')

    def test_capture_loss_finalizes_once_and_reopens(self):
        v=FixedVAD();v.p=.95;m=SmartMicrophone(pipeline_settings(),v)
        m.process(np.full(512*4,100,dtype='<i2').tobytes())
        now=time.monotonic()+3
        actions=m.recover(now)
        self.assertEqual([a.kind for a in actions],['end'])
        self.assertEqual(m.state,GateState.WAITING_FOR_SPEECH)
        self.assertEqual(m.recover(now+3),[])
        self.assertTrue(any(a.kind=='start' for a in m.process(np.full(512*4,100,dtype='<i2').tobytes())))

    def test_every_transient_state_is_bounded_without_fake_audio(self):
        for state in (GateState.SPEECH_CANDIDATE,GateState.SPEECH_ACTIVE,GateState.TRAILING_SILENCE,GateState.FINALIZING):
            m=SmartMicrophone(vad=FixedVAD());m.state=state
            m.open=state in {GateState.SPEECH_ACTIVE,GateState.TRAILING_SILENCE}
            actions=m.recover(time.monotonic()+3)
            self.assertEqual(m.state,GateState.WAITING_FOR_SPEECH)
            self.assertTrue(all(a.kind=='end' for a in actions))

    def test_continuous_activation_is_segmented_after_sixty_seconds(self):
        m=SmartMicrophone(vad=FixedVAD());m.open=True;m.state=GateState.SPEECH_ACTIVE
        now=time.monotonic();m.opened_at=now-61;m.last_frame_at=now
        self.assertEqual([a.kind for a in m.recover(now)],['end'])

    def test_calibration_settling_cannot_close_gate_forever(self):
        m=SmartMicrophone(vad=FixedVAD());q=m.quality;q.status='settling'
        for _ in range(625):q.observe(np.ones(512),.4,10,False)
        self.assertFalse(q.active);self.assertEqual(q.status,'retry_silence')


class EndpointHotfixTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=phase9_tests.EndpointTests();await self.h.asyncSetUp()
    async def asyncTearDown(self):await self.h.asyncTearDown()
    async def test_stable_ignores_stale_settings_and_calibration(self):
        await self.h.ws.send({'type':'smart_mic','pipeline':'phase9','profile':'high_noise',
                              'enhancement':'gtcrn','threshold':.95,'closeTalk':True,'calibrate':True})
        await asyncio.sleep(.04);await self.h.audio(.72,4)
        self.assertEqual(self.h.microphone.settings.enhancement,'none')
        self.assertTrue(self.h.microphone.open)
        self.assertFalse(self.h.microphone.quality.active)
    async def test_old_page_cannot_silently_enable_experimental_pipeline(self):
        await self.h.ws.send({'type':'smart_mic','profile':'office','enhancement':'gtcrn','calibrate':True})
        await asyncio.sleep(.04);await self.h.audio(.95,4)
        self.assertEqual(self.h.microphone.settings.pipeline,'phase9')
        self.assertEqual(self.h.microphone.settings.enhancement,'none')
        self.assertFalse(self.h.microphone.quality.active)
    async def test_lost_capture_finalizes_accepted_audio_without_duplicate(self):
        await self.h.audio(.95,4)
        await self.h.wait(lambda:any(k=='finalize' for k,_ in self.h.dg[-1].wire))
        await asyncio.sleep(.3)
        self.assertEqual(sum(k=='finalize' for k,_ in self.h.dg[-1].wire),1)
        self.assertEqual(self.h.microphone.state,GateState.WAITING_FOR_SPEECH)
        self.assertFalse(any(e.get('speaker')=='bot' for e in self.h.ws.events))
    async def test_provider_finalize_send_timeout_is_visible_and_does_not_hang_gate(self):
        async def stalled():await asyncio.Event().wait()
        self.h.dg[-1].finalize=stalled
        await self.h.audio(.95,4);await self.h.audio(.01,13)
        await self.h.wait(lambda:any('finalization send timed out' in e.get('message','') for e in self.h.ws.events))
        self.assertEqual(self.h.microphone.state,GateState.WAITING_FOR_SPEECH)
        self.assertFalse(any(e.get('speaker')=='bot' for e in self.h.ws.events))

if __name__=='__main__':unittest.main()
