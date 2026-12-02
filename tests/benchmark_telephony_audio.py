"""Offline recognition benchmark using existing authorized synthetic speech only.

Run from the repository root. Writes generated WAV variants and JSON under ignored
scratch/telephony_foundation. Vosk results do not predict Deepgram or PSTN quality.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import re
import time
import tracemalloc
import wave
import numpy as np
from vosk import KaldiRecognizer
from voicebot.stt import VoskModelManager
from telephony.audio import PCMResampler,pcm16,encode_pcm,mulaw_encode,mulaw_decode
from telephony.monitoring import process_memory


def words(text):return re.findall(r'[a-z0-9]+',text.lower())
def wer(reference,hypothesis):
    a,b=words(reference),words(hypothesis); row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1):nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]/max(1,len(a))


def convert(data,source,target,chunk_samples=160):
    resampler=PCMResampler(source,target); times=[]; chunks=[]
    for offset in range(0,len(data),chunk_samples*2):
        start=time.perf_counter();chunks.append(resampler.process(data[offset:offset+chunk_samples*2]));times.append((time.perf_counter()-start)*1000)
    return b''.join(chunks),times


def main():
    root=Path(__file__).resolve().parents[1]; out=root/'scratch/telephony_foundation/audio';out.mkdir(parents=True,exist_ok=True)
    manager=VoskModelManager(); results=[]
    if manager.model is None:raise RuntimeError('Existing offline Vosk model required for recognition benchmark')
    sources={'phase9_hello':'Hello','refinement_no':'No',
             'refinement_slow':'I have Medicare Part A and Part B and I am seventy four years old',
             'refinement_very_slow':'I have Medicare Part A and Part B and I am seventy four years old'}
    memory_before=process_memory();tracemalloc.start();started=time.perf_counter();cpu=time.process_time()
    for name,reference in sources.items():
        x=np.load(root/'tests/fixtures'/f'{name}.npy')
        original=encode_pcm(x*32768)
        narrow,down_times=convert(original,16000,8000)
        restored,up_times=convert(narrow,8000,16000)
        codec=mulaw_decode(mulaw_encode(narrow)); codec_restored,codec_times=convert(codec,8000,16000)
        rng=np.random.default_rng(300);noise=rng.normal(0,220,len(x))+120*np.sin(np.arange(len(x))*2*np.pi*80/16000)
        noisy=encode_pcm(x*32768+noise)
        variants={'original_16k':(original,16000,[]), 'narrowband_8k':(narrow,8000,down_times),
                  'resampled_16k':(restored,16000,up_times),'mulaw_roundtrip_8k':(codec,8000,codec_times),
                  'ordinary_noise_16k':(noisy,16000,[]),'interrupted_16k':(original[:len(original)//4*2],16000,[])}
        for variant,(data,rate,timings) in variants.items():
            with wave.open(str(out/f'{name}_{variant}.wav'),'wb') as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(data)
            # Normalization is mandatory for the selected 16k model/VAD path.
            normalized=convert(data,8000,16000)[0] if rate==8000 else data
            recognizer=KaldiRecognizer(manager.model,16000);parts=[];recognition_started=time.perf_counter()
            padded=bytes(16000)+normalized+bytes(32000)
            for offset in range(0,len(padded),3200):
                if recognizer.AcceptWaveform(padded[offset:offset+3200]):parts.append(json.loads(recognizer.Result()).get('text',''))
            parts.append(json.loads(recognizer.FinalResult()).get('text',''));hypothesis=' '.join(p for p in parts if p)
            signal=pcm16(data).astype(np.float64)
            results.append({'fixture':name,'variant':variant,'sample_rate':rate,'reference':reference,
                            'recognized':hypothesis,'word_error_rate':wer(reference,hypothesis),
                            'duration_seconds':len(signal)/rate,'clipped_samples':int(np.sum(np.abs(signal)>=32767)),
                            'peak_sample':float(np.max(np.abs(signal))) if len(signal) else 0,
                            'conversion_ms_p95':float(np.percentile(timings,95)) if timings else 0.,
                            'recognition_ms':(time.perf_counter()-recognition_started)*1000,
                            'intentional_truncation':variant.startswith('interrupted')})
        # Exact stream-vs-single-buffer continuity is measured independently of ASR.
        assert narrow==PCMResampler(16000,8000,max_samples=len(pcm16(original))+1).process(original)
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    summary={variant:{'mean_wer':float(np.mean([r['word_error_rate'] for r in results if r['variant']==variant])),
                     'clipped_samples':sum(r['clipped_samples'] for r in results if r['variant']==variant)} for variant in variants}
    report={'synthetic_only':True,'provider':'local Vosk small en-us; no cloud calls',
            'note':'8k variants normalized to 16k for recognition; interrupted WER intentionally uses full reference. Four fixtures are not a representative telephone corpus.',
            'packet_continuity_exact':True,'cpu_ms':(time.process_time()-cpu)*1000,
            'wall_ms':(time.perf_counter()-started)*1000,'python_traced_peak_bytes':peak,
            'memory_before':memory_before,'memory_after':process_memory(),'summary':summary,'results':results}
    (out.parent/'audio_benchmark.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))


if __name__=='__main__':main()
