import unittest
from pathlib import Path
import numpy as np
from voicebot.smart_mic import SmartMicrophone,pipeline_settings
ROOT=Path(__file__).resolve().parents[1]
class RefinementAudioTests(unittest.TestCase):
    def test_working_default_parameters_preserved(self):
        s=pipeline_settings()
        self.assertEqual((s.threshold,s.end_threshold,s.minimum_speech_ms,s.pre_roll_ms,s.trailing_ms),(.7,.35,128,300,416))
        self.assertEqual(s.enhancement,'none')
    def test_real_quiet_short_and_slow_samples_open_and_finalize(self):
        fixtures=ROOT/'tests/fixtures'
        for path,gain in [(fixtures/'phase9_hello.npy',.03),(fixtures/'refinement_no.npy',.06),
                          (fixtures/'refinement_slow.npy',.15),(fixtures/'refinement_very_slow.npy',1)]:
            a=np.concatenate((np.zeros(16000),np.load(path)*gain,np.zeros(16000)))
            m=SmartMicrophone(pipeline_settings());seen=[]
            for off in range(0,len(a),512):
                for action in m.process(np.clip(a[off:off+512]*32768,-32768,32767).astype('<i2').tobytes()):
                    if action.kind in {'start','end'}:seen.append((action.kind,off))
            self.assertEqual([e[0] for e in seen],['start','end'])
            self.assertLessEqual((seen[0][1]-16000)/16,192)
    def test_minor_noise_does_not_open_stable_gate(self):
        rng=np.random.default_rng(182)
        m=SmartMicrophone(pipeline_settings())
        for _ in range(100):
            a=(rng.normal(0,100,512)).astype('<i2').tobytes()
            self.assertFalse(m.process(a))
if __name__=='__main__':unittest.main()
