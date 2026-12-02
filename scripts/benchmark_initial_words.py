"""Offline-only initial-word ablations; never selects a runtime audio preset."""
import argparse
import json
from collections import deque
from pathlib import Path
try:
    from .benchmark_quiet_speech import cases, evaluate, ROOT
except ImportError:
    from benchmark_quiet_speech import cases, evaluate, ROOT
from voicebot.smart_mic import SmartMicrophone


class CandidateBufferMic(SmartMicrophone):
    """Offline experiment: retain up to 1024 ms after Silero reaches 0.2.

    Keep the original 0.7/four-frame confirmation. Forget the extended window
    after eight consecutive sub-0.2 frames; mute/reset still clears all PCM.
    """
    def __init__(self,settings,*,vad):
        super().__init__(settings,vad=vad)
        original=vad.probability
        self.weak_quiet_frames=0
        def probability(frame):
            p=original(frame)
            self.weak_quiet_frames=self.weak_quiet_frames+1 if p<.2 else 0
            if not self.open:
                size=32 if p>=.2 or (self.pre_roll.maxlen==32 and self.weak_quiet_frames<8) else 10
                if self.pre_roll.maxlen!=size:self.pre_roll=deque(self.pre_roll,maxlen=size)
            return p
        vad.probability=probability

VARIANTS = {
    'stable': (1, {}, False),
    'gain8': (8, {}, False),
    'gain8_pre448': (8, {'pre_roll_ms':448}, False),
    'gain8_pre640': (8, {'pre_roll_ms':640}, False),
    'gain8_pre1024': (8, {'pre_roll_ms':1024}, False),
    'gain8_onset96': (8, {'minimum_speech_ms':96}, False),
    'gain8_continuity': (8, {}, True),
    'gain8_pre640_continuity': (8, {'pre_roll_ms':640}, True),
    'gain8_pre448_continuity': (8, {'pre_roll_ms':448}, True),
    'gain8_candidate_buffer': (8, {}, False),
    'gain8_pre448_continuity_outputgain': (8, {'pre_roll_ms':448}, True),
}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--variants',nargs='+',choices=list(VARIANTS),default=list(VARIANTS))
    parser.add_argument('--recognize',action='store_true')
    parser.add_argument('--output',type=Path,help='Distinct local result path for independent runs')
    args=parser.parse_args();model=None
    if args.recognize:
        from voicebot.stt import VoskModelManager
        model=VoskModelManager().model
        if model is None:raise RuntimeError('Local Vosk model required')
    rows=[];corpus=list(cases())
    for name in args.variants:
        cap,overrides,continuity=VARIANTS[name]
        group=[evaluate(c,name,model,overrides=overrides,gain_cap=cap,preserve_pcm=continuity,
                       mic_factory=CandidateBufferMic if name=='gain8_candidate_buffer' else None,
                       output_gain_cap=8 if name.endswith('_outputgain') else 1) for c in corpus]
        rows.extend(group)
        print(name,'missed',sum(c['missed'] for r in group for c in r['clipping']),
              'initial_loss_spans',sum(c['initial_lost_ms']>0 for r in group for c in r['clipping']),
              'noise_opens',sum(r['gate_opens'] for r in group if r['category']=='non_speech'),flush=True)
    out=ROOT/'scratch/initial_words';out.mkdir(parents=True,exist_ok=True)
    destination=args.output or out/('recognition.json' if args.recognize else 'comparison.json')
    destination.write_text(json.dumps({
        'variants':VARIANTS,'rows':rows,'limits':'Offline synthetic comparisons. Continuity replays original PCM for gated zeroed frames; no gate timing change. Not physical microphone, Deepgram or response-latency evidence.'},indent=2)+'\n')

if __name__=='__main__':main()
