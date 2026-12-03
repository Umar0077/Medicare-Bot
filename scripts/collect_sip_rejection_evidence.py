"""Collect historical private journals/reports without starting or changing services."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telephony.sip_diagnostics import classify_private_log


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--stamp',required=True)
    a=p.parse_args();root=Path(a.root).resolve()
    if root.parent!=Path('/var/lib/lisa-sip-lab') or not root.name.startswith('private-') or not re.fullmatch(r'\d{8}T\d{6,12}Z',a.stamp):
        raise SystemExit('Explicit private root and run timestamp required')
    report={'scope':'historical_private_read_only','credentials_exported':False,'journals':{},'cases':[]}
    for role in ('bot','return'):
        unit='lisa-sip-audit-'+role+'-'+a.stamp+'.service'
        try:
            result=subprocess.run(['journalctl','--no-pager','-o','cat','-u',unit],capture_output=True,text=True,timeout=20)
            report['journals'][role]=classify_private_log(result.stdout) if result.returncode==0 else {'inspection':'unavailable'}
        except (OSError,subprocess.TimeoutExpired):report['journals'][role]={'inspection':'unavailable'}
    try:
        raw=(root/('comprehensive-'+a.stamp)/'acceptance/report.json').read_text()
        if len(raw)>4194304:raise ValueError()
        data=json.loads(raw)
        for case in data.get('cases',[])[:5]:
            rejected=re.fullmatch(r'caller_invite_rejected_(\d{3})',str(case.get('failure','')))
            report['cases'].append({'greeting':case.get('scenario')=='greeting',
                'failed_at_invite':case.get('stage')=='authenticated_sip_invite',
                'sip_rejection_status':int(rejected[1]) if rejected else None,
                'zero_inbound_rtp':case.get('caller_packets')==0 and case.get('closer_packets')==0,
                'transaction_evidence_recorded':bool(case.get('caller_sip_evidence'))})
    except (OSError,ValueError,TypeError):report['acceptance_report']='unavailable'
    report['limitation']='Historical absent SIP transactions and suppressed NOTICE messages cannot be reconstructed.'
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
