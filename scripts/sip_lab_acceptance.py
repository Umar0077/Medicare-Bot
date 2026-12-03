"""Capture fresh isolated SIP evidence; never promotes media energy to semantics."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import wave
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telephony.sip_lab import alias
from scripts.sip_lab_agi import rpc


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--control', default='/run/lisa-sip-lab/control.sock')
    p.add_argument('--recordings', required=True)
    p.add_argument('--caller-uniqueid', required=True)
    p.add_argument('--scenario', choices=['greeting','refusal','optout','interruption','handoff'], required=True)
    p.add_argument('--output', required=True)
    args=p.parse_args()
    correlation=alias(args.caller_uniqueid)
    health=rpc({'op':'health'}, args.control)
    rows=[row for row in health.get('reports',[]) if row.get('caller_alias')==correlation]
    output=Path(args.output)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    report={'scenario':args.scenario, 'call':rows[0] if len(rows)==1 else None,
        'status':'REQUIRES_SEMANTIC_AND_REMOTE_CLOSER_REVIEW', 'actual_vicidial_verified':False,
        'live_control_enabled':False, 'audio':{}}
    for direction in ('incoming','outgoing'):
        path=Path(args.recordings)/(args.caller_uniqueid+'-'+direction+'.wav')
        with wave.open(str(path)) as audio:
            if (audio.getnchannels(),audio.getsampwidth(),audio.getframerate())!=(1,2,8000):
                raise ValueError('unexpected_telephone_recording_format')
            report['audio'][direction]={'seconds':audio.getnframes()/8000,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        shutil.copyfile(path, output/(direction+'.wav'))
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['status'])
    return 0 if len(rows)==1 else 2


if __name__=='__main__':
    raise SystemExit(main())
