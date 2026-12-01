import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch
import numpy as np
from voicebot.audio_enhancement import GTCRNEnhancer
from voicebot.microphone_quality import MicrophoneQuality
from voicebot.smart_mic import SmartMicrophone,MicSettings,profile_settings

class Probability:
    p=.95
    def reset(self):pass
    def probability(self,frame):return self.p

class EnhancementTests(unittest.TestCase):
    def test_identity_stft_preserves_every_sample_with_exact_delay(self):
        class Identity:
            def run(self,_,x):return [x['mix'],x['conv_cache'],x['tra_cache'],x['inter_cache']]
        rng=np.random.default_rng(10);audio=rng.normal(0,.1,2048).astype(np.float32)
        for strength in ('light','balanced','strong'):
            enhancer=GTCRNEnhancer(strength);enhancer.model=Identity()
            out=np.concatenate([enhancer.process(a)[0] for a in audio.reshape(-1,512)])
            np.testing.assert_allclose(out[256:],audio[:-256],atol=1e-7)
            self.assertLess(np.max(np.abs(out[:256])),1e-7)
    def test_real_model_state_is_session_local(self):
        a,b=GTCRNEnhancer(),GTCRNEnhancer()
        out,_=a.process(np.ones(512,np.float32)*.02)
        self.assertTrue(np.isfinite(out).all());self.assertTrue(np.all(b.conv==0))
        a.reset();self.assertTrue(np.all(a.conv==0));self.assertTrue(np.all(a.overlap==0))
    def test_unknown_strength_or_profile_rejected(self):
        for kwargs in ({'profile':'unknown'},{'strength':'maximum'},{'enhancement':'remote'}):
            with self.assertRaises(ValueError):profile_settings(**kwargs)
    def test_profiles_have_distinct_gate_parameters(self):
        a,b,c=[profile_settings(p) for p in ('quiet','office','high_noise')]
        self.assertLess(a.minimum_speech_ms,b.minimum_speech_ms)
        self.assertLess(b.minimum_speech_ms,c.minimum_speech_ms)
        self.assertLess(a.trailing_ms,c.trailing_ms)
        self.assertEqual(b.strength,'balanced')
    def test_no_legacy_filter_stacking(self):
        mic=SmartMicrophone(profile_settings('office',denoise=True))
        with patch.object(mic.denoiser,'process',side_effect=AssertionError('stacked')):
            mic.process(bytes(1024))
        self.assertEqual(mic.snapshot()['enhancement'],'gtcrn')

class CalibrationTests(unittest.TestCase):
    def test_silence_then_speech_levels_and_clipping(self):
        q=MicrophoneQuality();q.start()
        for _ in range(94):q.observe(np.ones(512)*.01,.01,327.68,True)
        self.assertEqual(q.status,'speak')
        for _ in range(188):q.observe(np.ones(512)*.1,.95,3276.8,False)
        self.assertEqual(q.status,'settling')
        for _ in range(13):q.observe(np.zeros(512),0,0,True)
        self.assertEqual(q.status,'complete');self.assertAlmostEqual(q.calibration_noise,327.68)
        self.assertAlmostEqual(q.reference_speech,3276.8)
        q.observe(np.ones(512),.99,32768,False)
        s=q.snapshot(327.68,3276.8);self.assertAlmostEqual(s['estimated_snr_db'],20)
        self.assertGreater(s['clipped_sample_percent'],0)
        self.assertEqual(len(s['vad_probability_p10_p50_p90']),3)
    def test_speech_cannot_calibrate_noise_floor(self):
        q=MicrophoneQuality();q.start()
        for _ in range(94):q.observe(np.ones(512)*.1,.95,3276.8,False)
        self.assertEqual(q.status,'retry_silence');self.assertIsNone(q.calibration_noise)
    def test_no_speech_is_retry_not_success(self):
        q=MicrophoneQuality();q.start()
        for _ in range(282):q.observe(np.zeros(512),0,0,True)
        self.assertEqual(q.status,'retry_speech');self.assertIsNone(q.reference_speech)
    def test_guided_calibration_never_forwards_phrase(self):
        vad=Probability();mic=SmartMicrophone(vad=vad);mic.start_calibration()
        vad.p=.01
        self.assertEqual(mic.process(bytes(1024*94)),[])
        vad.p=.95
        self.assertEqual(mic.process(np.full(512*188,1000,dtype='<i2').tobytes()),[])
        self.assertEqual(mic.quality.status,'settling')
        vad.p=.01;self.assertEqual(mic.process(bytes(1024*13)),[])
        self.assertEqual(mic.quality.status,'complete');self.assertFalse(mic.pre_roll)
        self.assertEqual(mic.bytes_sent,0)
    def test_reference_is_ephemeral_and_new_calibration_clears_it(self):
        a,b=MicrophoneQuality(),MicrophoneQuality();a.reference_speech=1500
        self.assertIsNone(b.reference_speech);a.start();self.assertIsNone(a.reference_speech)

class ProfileGateTests(unittest.TestCase):
    def test_full_captured_tail_preserves_resumed_syllable_before_vad_rise(self):
        vad=Probability();mic=SmartMicrophone(profile_settings('office',enhancement='none'),vad)
        mic.process(np.full(512*4,1000,dtype='<i2').tobytes())
        vad.p=.01
        tail=mic.process(np.full(512*13,200,dtype='<i2').tobytes())
        audio=[a.pcm for a in tail if a.kind=='audio']
        self.assertEqual(audio[:-1],[np.full(512,200,dtype='<i2').tobytes()]*13)
        self.assertEqual(audio[-1],bytes(2048));self.assertEqual(tail[-1].kind,'end')
    def test_calibrated_distant_level_rejected_but_quiet_speech_preserved(self):
        vad=Probability();mic=SmartMicrophone(profile_settings('office',enhancement='none'),vad)
        mic.quality.reference_speech=1500
        self.assertEqual(mic.process(np.full(512*20,60,dtype='<i2').tobytes()),[])
        a=mic.process(np.full(512*4,225,dtype='<i2').tobytes())
        self.assertTrue(any(x.kind=='start' for x in a))
        self.assertGreater(mic.foreground_rejected_frames,0)
    def test_quiet_profile_does_not_apply_calibrated_energy_cutoff(self):
        mic=SmartMicrophone(profile_settings('quiet',enhancement='none'),Probability())
        mic.quality.reference_speech=2000
        self.assertTrue(any(a.kind=='start' for a in mic.process(np.full(512*3,2,dtype='<i2').tobytes())))
    def test_profile_reset_never_reuses_preroll_or_enhancer_history(self):
        mic=SmartMicrophone(profile_settings('quiet'))
        mic.process(np.ones(512,dtype='<i2').tobytes());mic.settings=profile_settings('high_noise');mic.reset()
        self.assertFalse(mic.pre_roll);self.assertTrue(np.all(mic.enhancer.previous==0))
    def test_high_noise_low_snr_uses_bounded_extra_confirmation(self):
        vad=Probability();vad.p=.8;mic=SmartMicrophone(profile_settings('high_noise',enhancement='none'),vad)
        mic.noise_floor=100
        self.assertEqual(mic.process(np.full(512*5,100,dtype='<i2').tobytes()),[])
        self.assertTrue(any(a.kind=='start' for a in mic.process(np.full(512,100,dtype='<i2').tobytes())))
    def test_mute_and_echo_reset_enhancer_without_forwarding(self):
        mic=SmartMicrophone(profile_settings('office'));mic.process(bytes(1024))
        self.assertEqual(mic.process(bytes(4096),blocked=True),[])
        self.assertFalse(mic.open);self.assertTrue(np.all(mic.enhancer.conv==0))
    def test_enhanced_short_hello_real_vad(self):
        hello=np.load(Path(__file__).parent/'fixtures/phase9_hello.npy')
        a=np.concatenate((np.zeros(16000),hello,np.zeros(16000)))
        for profile in ('quiet','office','high_noise'):
            mic=SmartMicrophone(profile_settings(profile));events=[]
            for i in range(0,len(a),512):events.extend(mic.process((a[i:i+512]*32768).astype('<i2').tobytes()))
            self.assertEqual(sum(e.kind=='start' for e in events),1,profile)
            self.assertEqual(sum(e.kind=='end' for e in events),1,profile)

class EndpointQualityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from test_phase9_microphone import EndpointTests
        self.h=EndpointTests();await self.h.asyncSetUp()
    async def asyncTearDown(self):await self.h.asyncTearDown()
    async def test_profile_message_applies_default_threshold_and_resets_candidate(self):
        await self.h.audio(.95,3)
        await self.h.ws.send({'type':'smart_mic','enabled':True,'pipeline':'experimental','profile':'high_noise','enhancement':'none'})
        await asyncio.sleep(.03)
        await self.h.audio(.72,8)
        self.assertFalse(self.h.dg[-1].wire)
        self.assertEqual(self.h.microphone.settings.threshold,.75)
        self.assertEqual(self.h.microphone.settings.strength,'strong')
    async def test_calibration_is_local_and_session_reset_clears_statistics(self):
        await self.h.ws.send({'type':'smart_mic','enabled':True,'pipeline':'experimental','profile':'legacy','enhancement':'none','calibrate':True})
        await asyncio.sleep(.03)
        await self.h.audio(.01,94);await self.h.audio(.95,188);await self.h.audio(.01,13)
        self.assertEqual(self.h.microphone.quality.status,'complete')
        self.assertFalse(self.h.dg[-1].wire)
        await self.h.ws.send({'type':'control','action':'reset'})
        await asyncio.sleep(.03);await self.h.audio(.01,4)
        self.assertIsNone(self.h.microphone.quality.reference_speech)
        self.assertEqual(self.h.microphone.quality.status,'not_calibrated')
    async def test_older_complete_final_cannot_interrupt_current_speech(self):
        await self.h.audio(.95,4)
        await self.h.dg[-1].emit('My test number is seventy four.')
        await asyncio.sleep(.2)
        self.assertFalse(any(e.get('speaker')=='bot' for e in self.h.ws.events))
        await self.h.audio(.95,8);await self.h.audio(.01,13)
        await self.h.dg[-1].emit('Sorry, I mean seventy five.')
        await self.h.wait(lambda:any(e.get('speaker')=='bot' for e in self.h.ws.events))
        users=[e['text'] for e in self.h.ws.events if e.get('speaker')=='user']
        self.assertEqual(users,['My test number is seventy four. Sorry, I mean seventy five.'])

if __name__=='__main__':unittest.main()
