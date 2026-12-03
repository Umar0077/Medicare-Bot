"""Read existing private handoff evidence; optional synthetic WAV ASR, no telephone operations."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import wave
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.synthetic_sip_acceptance import transcribe

CALL_FIELDS=('conversation_outcome','handoff','bot_text','terminal_response','route_attempts','media_detach',
             'return_issued','media_closed','caller_terminal_observed','observation_gap',
             'guard_stopped','suppression_write_failed')
CASE_FIELDS=('scenario','stage','status','error_type','failure','endpoint_failures',
             'caller_packets','closer_packets','closer_sip_evidence','call_evidence')


def safe_case(case):
    result={k:case[k] for k in CASE_FIELDS if k in case}
    call=case.get('call',{})
    result['call_report_present']=bool(call)
    result['call']={k:call[k] for k in CALL_FIELDS if k in call}
    last=case.get('last_call_status',{})
    result['last_call_status']={k:last[k] for k in ('finished','ready','completed','listening',
        'return_issued','conversation_outcome','handoff','bot_text','terminal_response','route_attempts','media_detach') if k in last}
    return result


def bounded_file(path,root,limit):
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('private_evidence_path_required')
    if not path.is_file() or path.stat().st_size>limit:
        raise ValueError('evidence_missing_or_oversized')
    return path


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--stamp',required=True)
    p.add_argument('--transcribe-existing-synthetic',action='store_true')
    a=p.parse_args();root=Path(a.root).resolve()
    if root.parent!=Path('/var/lib/lisa-sip-lab') or not root.name.startswith('private-') or not re.fullmatch(r'\d{8}T\d{6,12}Z',a.stamp):
        raise SystemExit('Explicit private lab root and run timestamp required')
    run=root/('comprehensive-'+a.stamp)/'acceptance'
    report_path=bounded_file(run/'report.json',root,4194304)
    data=json.loads(report_path.read_text())
    output={'scope':'existing_synthetic_recordings_only','new_calls':False,'cases':[]}
    key=None
    if a.transcribe_existing_synthetic:
        credential=Path('/etc/lisa-sip-lab/deepgram')
        info=credential.stat()
        if credential.is_symlink() or info.st_uid!=0 or info.st_mode&0o077 or not 0<info.st_size<8192:
            raise SystemExit('Protected synthetic provider credential required')
        key=credential.read_text().strip()
        if not key:raise SystemExit('Empty provider credential')
    for case in data.get('cases',[]):
        scenario=case.get('scenario')
        if scenario not in {'handoff','withdraw_ringing'}:continue
        result=safe_case(case);result['recordings']={}
        for name in ('caller-received.wav','caller-sent.wav','closer-received.wav'):
            row={};result['recordings'][name]=row
            try:
                path=bounded_file(run/scenario/name,root,64*1024*1024)
                with wave.open(str(path),'rb') as audio:
                    frames=audio.getnframes();row.update(frames=frames,sample_rate=audio.getframerate(),duration_seconds=frames/audio.getframerate())
                row['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
                if key and frames:row['asr']=transcribe(path,key)
                elif not frames:row['asr_status']='no_frames'
                else:row['asr_status']='not_requested'
            except Exception as exc:
                row.update(review_status='unavailable_or_failed',error_type=type(exc).__name__)
        output['cases'].append(result)
    print(json.dumps(output,indent=2))


if __name__=='__main__':main()
