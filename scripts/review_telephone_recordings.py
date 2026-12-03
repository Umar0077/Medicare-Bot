"""Review authorized synthetic WAVs with real Nova-3; never infer live STT callbacks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.request
import urllib.parse
import wave
import numpy as np


def pcm(path):
    with wave.open(str(path)) as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 8000):
            raise ValueError('Expected mono PCM16 8 kHz')
        samples = np.frombuffer(stream.readframes(stream.getnframes()), '<i2').astype(float)
    frames = samples[:len(samples)//160*160].reshape(-1, 160)
    active = np.sqrt(np.mean(frames*frames, axis=1)) > 100
    edges = np.diff(np.r_[False, active, False].astype(int))
    spans = list(zip(np.where(edges == 1)[0]*.02, np.where(edges == -1)[0]*.02))
    return samples, active, {'duration_seconds': len(samples)/8000,
        'clipped_samples': int(np.count_nonzero(np.abs(samples) >= 32767)),
        'activity_spans': spans, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--authorized-synthetic', action='store_true', required=True)
    args = parser.parse_args()
    key = os.environ.get('DEEPGRAM_API_KEY')
    if not key and Path('.env').exists():
        for line in Path('.env').read_text(encoding='utf-8-sig').splitlines():
            if line.startswith('DEEPGRAM_API_KEY='):
                key = line.split('=', 1)[1].strip().strip('"\'')
    if not key:
        raise SystemExit('Deepgram key not configured; no transcription attempted')
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    review = {'method': 'Deepgram prerecorded Nova-3, no keyword prompting',
              'transcripts_are_machine_recognition_not_ground_truth': True,
              'activity_measurement': '20 ms RMS > 100 PCM units; not semantic speech labels', 'scenarios': []}
    url = 'https://api.deepgram.com/v1/listen?'+urllib.parse.urlencode(
        dict(model='nova-3', language='en', punctuate='true', utterances='true'))
    for report_path in sorted(Path(args.root).rglob('report.json')):
        supplied = json.loads(report_path.read_text())
        folder = report_path.parent
        scenario = {'scenario': supplied['scenario'], 'recording_report': supplied, 'directions': {}}
        masks = {}
        for name in ('incoming', 'outgoing', 'closer'):
            path = folder/(name+'.wav')
            if name == 'closer' and not path.exists():
                scenario['directions'][name] = {'available': False, 'reason': 'No separate closer recording supplied'}
                continue
            samples, mask, measurements = pcm(path)
            masks[name] = mask
            if name == 'closer':
                spectrum = np.abs(np.fft.rfft(samples))**2
                frequency = np.fft.rfftfreq(len(samples), 1/8000)
                measurements['880hz_energy_fraction'] = float(spectrum[np.abs(frequency-880)<5].sum()/max(1, spectrum.sum()))
            else:
                request = urllib.request.Request(url, data=path.read_bytes(), headers={
                    'Authorization': 'Token '+key, 'Content-Type': 'audio/wav'}, method='POST')
                with urllib.request.urlopen(request, timeout=45) as response:
                    result = json.load(response)
                alternative = result['results']['channels'][0]['alternatives'][0]
                measurements['transcript'] = alternative['transcript']
                measurements['confidence'] = alternative['confidence']
                measurements['words'] = alternative.get('words', [])
                measurements['utterances'] = [{k: u[k] for k in ('start','end','transcript','confidence')}
                    for u in result['results'].get('utterances', [])]
                measurements['model_info'] = result.get('metadata', {}).get('model_info', {})
            scenario['directions'][name] = measurements
        count = min(len(masks['incoming']),len(masks['outgoing']))
        scenario['overlap_ms'] = int(np.count_nonzero(masks['incoming'][:count] & masks['outgoing'][:count])*20)
        review['scenarios'].append(scenario)
        (output/'review.json').write_text(json.dumps(review, indent=2)+'\n')
        print(scenario['scenario'], 'reviewed', flush=True)
    lines = ['# Actual recording review', '', 'Machine-generated Nova-3 transcripts; uncertain words are not corrected by assumption.', '']
    for scenario in review['scenarios']:
        lines += ['## '+scenario['scenario'], '']
        turns = []
        for direction, role in (('incoming', 'Caller'), ('outgoing', 'Lisa')):
            turns += [(u['start'],u['end'],role,u['transcript']) for u in scenario['directions'][direction]['utterances']]
        for start,end,role,text in sorted(turns):
            lines.append(f'- {start:.2f}–{end:.2f}s **{role}:** {text}')
        lines += ['', f"RMS activity overlap: {scenario['overlap_ms']} ms. Semantic acceptance requires content review.", '']
    (output/'dialogue.md').write_text('\n'.join(lines), encoding='utf-8')


if __name__ == '__main__':
    main()
