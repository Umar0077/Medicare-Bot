"""Offline, paired quiet-speech experiments. Candidates do not change runtime defaults."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import json,time,hashlib,argparse
from dataclasses import replace,asdict
import numpy as np
from voicebot.smart_mic import SmartMicrophone,pipeline_settings,SileroVAD

FIX=ROOT/'tests/fixtures'
PHRASE='I have Medicare Part A and Part B and I am seventy four years old'


def noise(kind,n,seed=303):
    rng=np.random.default_rng(seed);white=rng.normal(0,1,n);t=np.arange(n)/16000
    if kind=='silence':return np.zeros(n,np.float32)
    if kind=='fan':x=np.convolve(white,np.ones(45)/45,'same')+.06*np.sin(2*np.pi*80*t)
    elif kind=='keyboard':
        x=white*.005
        for first in rng.integers(0,n-400,max(1,int(n/16000*4))):
            x[first:first+400]+=white[first:first+400]*np.exp(-np.arange(400)/55)
    elif kind=='office':x=noise('fan',n,seed)+noise('keyboard',n,seed+1)
    else:x=white
    return (x/max(1e-9,np.sqrt(np.mean(x*x)))).astype(np.float32)


def cases():
    speech={'hello':(np.load(FIX/'phase9_hello.npy'),'hello'),
            'no':(np.load(FIX/'refinement_no.npy'),'no'),
            'yes':(np.load(FIX/'quiet_speech/yes.npy'),'yes'),
            'letter':(np.load(FIX/'quiet_speech/letter.npy'),'b'),
            'slow':(np.load(FIX/'refinement_slow.npy'),PHRASE),
            'very_slow':(np.load(FIX/'refinement_very_slow.npy'),PHRASE)}
    for name,(x,reference) in speech.items():
        for volume in (1,.03,.01,.003):
            a=np.concatenate((np.zeros(16000),x*volume,np.zeros(24000)))
            yield f'{name}_{volume}',a,[(16000,16000+len(x))],False,False,reference,'speech'
        for snr in (20,10,0):
            q=x*.01;a=np.concatenate((np.zeros(16000),q,np.zeros(24000)))
            a+=noise('office',len(a))*np.sqrt(np.mean(q*q))/10**(snr/20)
            yield f'{name}_quiet_office_{snr}dB',a,[(16000,16000+len(x))],False,False,reference,'office_speech'
    for kind in ('silence','fan','keyboard','office','white'):
        for amplitude in (.0003,.003,.03):
            yield f'{kind}_{amplitude}',noise(kind,160000)*amplitude,[],False,False,'','non_speech'
    first=np.load(FIX/'quiet_speech/first.npy');second=np.load(FIX/'quiet_speech/second.npy')
    for pause in (.25,.7,1.2):
        for volume in (1,.01):
            start=16000+len(first)+int(pause*16000)
            a=np.concatenate((np.zeros(16000),first*volume,np.zeros(int(pause*16000)),second*volume,np.zeros(24000)))
            yield f'pause_{pause}_{volume}',a,[(16000,16000+len(first)),(start,start+len(second))],False,False,'I have Medicare Part A and Part B','paused_speech'
    background=np.load(FIX/'quiet_speech/background.npy')
    for volume in (.01,.1,1):
        a=np.concatenate((np.zeros(16000),background*volume,np.zeros(24000)))
        yield f'background_{volume}',a,[],False,False,'','other_speaker'
    x=np.load(FIX/'refinement_slow.npy');a=np.concatenate((np.zeros(16000),x*.03,np.zeros(24000)))
    a+=np.resize(background,len(a))*.03
    yield 'overlapping_speech',a,[(16000,16000+len(x))],False,False,PHRASE,'overlap'
    echo=np.concatenate((np.zeros(16000),np.load(FIX/'quiet_speech/echo.npy'),np.zeros(24000)))
    yield 'echo_blocked',echo,[],True,True,'','guarded_echo'
    yield 'echo_duplex',echo,[],False,True,'','unguarded_echo'


class CandidateVAD:
    def __init__(self,cap=1):self.vad=SileroVAD();self.cap=cap;self.probs=[];self.gains=[]
    def reset(self):self.vad.reset()
    def probability(self,x):
        rms=float(np.sqrt(np.mean(x*x)))
        gain=max(1,min(self.cap,.02/max(rms,1e-8)))
        # Model-input only: original PCM output remains unchanged.
        p=self.vad.probability(x if self.cap == 1 else np.clip(x*gain,-.99,.99).astype(np.float32))
        self.probs.append(p);self.gains.append(gain);return p


def evaluate(case,variant,recognizer_model=None,*,overrides=None,gain_cap=None,preserve_pcm=False,mic_factory=None,output_gain_cap=1):
    name,a,spans,blocked,playback,reference,category=case
    settings=pipeline_settings()
    changes={'onset96':dict(minimum_speech_ms=96),'threshold65':dict(threshold=.65),
             'hysteresis25':dict(end_threshold=.25),'preroll448':dict(pre_roll_ms=448),
             'tail640':dict(trailing_ms=640)}
    settings=replace(settings,**changes.get(variant,{}))
    settings=replace(settings,**(overrides or {}))
    cap=gain_cap if gain_cap is not None else (int(variant[-1]) if variant.startswith('gain') else 1)
    vad=CandidateVAD(cap);mic=(mic_factory or SmartMicrophone)(settings,vad=vad)
    mask=np.zeros(len(a),bool);events=[];segments=[];current=[];cpu=time.process_time();work=[]
    for off in range(0,len(a),512):
        pcm=np.clip(a[off:off+512]*32768,-32768,32767).astype('<i2').tobytes();end=(off+len(pcm)//2)/16000
        begun=time.perf_counter();actions=mic.process(pcm,end,end*1000,blocked=blocked,playback=playback);work.append((time.perf_counter()-begun)*1000)
        for action in actions:
            if action.kind=='audio':
                last=min(len(a),round(action.browser_end_ms*16))
                first=max(0,last-len(action.pcm)//2)
                data=action.pcm
                if preserve_pcm:
                    data=np.clip(a[first:last]*32768,-32768,32767).astype('<i2').tobytes()
                if output_gain_cap>1:
                    decoded=np.frombuffer(data,dtype='<i2').astype(np.float32)/32768
                    gain=max(1,min(output_gain_cap,.02/max(float(np.sqrt(np.mean(decoded*decoded))),1e-8)))
                    data=np.clip(decoded*gain*32768,-32768,32767).astype('<i2').tobytes()
                current.append(data)
                if any(data):
                    mask[first:last]=True
            else:
                events.append({'kind':action.kind,'ms':end*1000})
                if action.kind=='end':segments.append(b''.join(current));current=[]
    if current:segments.append(b''.join(current))
    clipping=[]
    quantized=np.clip(a*32768,-32768,32767).astype('<i2')
    for first,last in spans:
        found=np.flatnonzero(mask[first:last]);audible=np.flatnonzero(quantized[first:last])
        lost=audible[~mask[first:last][audible]]
        clipping.append({'missed':not len(found),
            'initial_lost_ms':float(found[0]/16) if len(found) else (last-first)/16,
            'first_nonzero_sample_preserved':bool(len(audible) and mask[first+audible[0]]),
            'nonzero_samples_not_forwarded':int(len(lost)),
            'retained_percent':float(mask[first:last].mean()*100)})
    recognized=None
    if recognizer_model is not None and reference:
        from vosk import KaldiRecognizer
        parts=[]
        for data in segments:
            rec=KaldiRecognizer(recognizer_model,16000);rec.AcceptWaveform(data+bytes(32000));parts.append(json.loads(rec.FinalResult()).get('text',''))
        recognized=' '.join(parts)
    return {'variant':variant,'case':name,'category':category,'input_sha256':hashlib.sha256(np.asarray(a,dtype='<f4').tobytes()).hexdigest(),
            'duration_s':len(a)/16000,'events':events,'clipping':clipping,'gate_opens':sum(e['kind']=='start' for e in events),
            'first_forwarded_ms':next((e['ms'] for e in events if e['kind']=='start'),None),
            'end_delay_ms':events[-1]['ms']-spans[-1][1]/16 if spans and events and events[-1]['kind']=='end' else None,
            'max_probability':max(vad.probs,default=0),'max_gain':max(vad.gains,default=1),
            'forwarded_bytes':mic.bytes_sent,'compute_p95_ms':float(np.percentile(work,95)),
            'cpu_ms':(time.process_time()-cpu)*1000,'reference':reference,'recognized':recognized}


def main():
    variants=['baseline','gain2','gain4','gain8','onset96','threshold65','hysteresis25','preroll448','tail640']
    parser=argparse.ArgumentParser();parser.add_argument('--variants',nargs='+',choices=variants,default=variants);parser.add_argument('--recognize',action='store_true')
    parser.add_argument('--runtime-profiles',nargs='+',choices=['phase9','quiet_speech','experimental'])
    parser.add_argument('--case-names',nargs='+',help='Exact existing fixture names for a bounded matched comparison')
    args=parser.parse_args();model=None
    if args.recognize:
        from voicebot.stt import VoskModelManager
        model=VoskModelManager().model
        if model is None:raise RuntimeError('Local Vosk model required')
    corpus=list(cases());rows=[]
    if args.case_names:
        unknown=set(args.case_names)-{c[0] for c in corpus}
        if unknown:parser.error('Unknown fixture names: '+','.join(sorted(unknown)))
        corpus=[c for c in corpus if c[0] in args.case_names]
    if args.runtime_profiles:
        variants=args.runtime_profiles
    else:
        variants=args.variants
    for variant in variants:
        def runtime(settings, *, vad):
            return SmartMicrophone(pipeline_settings(variant),vad=vad)
        group=[evaluate(c,variant,model,mic_factory=runtime if args.runtime_profiles else None) for c in corpus];rows+=group
        print(variant,'missed',sum(x['missed'] for r in group for x in r['clipping']),
              'non_speech_opens',sum(r['gate_opens'] for r in group if r['category']=='non_speech'),flush=True)
    out=ROOT/'scratch/quiet_review';out.mkdir(parents=True,exist_ok=True)
    (out/('runtime_profiles.json' if args.runtime_profiles else 'recognition.json' if args.recognize else 'comparison.json')).write_text(json.dumps({'settings':{v:asdict(pipeline_settings(v)) for v in variants} if args.runtime_profiles else asdict(pipeline_settings()),'rows':rows,
        'limits':'Offline synthetic boundary proxies; no physical capture, Deepgram accuracy or voice-to-voice latency measurement. Background/overlap/unguarded echo are speech, not non-speech false positives.'},indent=2)+'\n')

if __name__=='__main__':main()
