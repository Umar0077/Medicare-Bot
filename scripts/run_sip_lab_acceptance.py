"""One administrator-run private repair/start/accept/stop cycle. No production writes."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telephony.sip_diagnostics import classify_private_log

REPO=Path(__file__).resolve().parents[1]
PROTECTED=('asterisk.service','medicare-voicebot-lab.service','medicare-telephone-gateway.service')
PRIVATE=('lisa-sip-lab.service','lisa-sip-pbx-bot.service','lisa-sip-pbx-return.service')


def run(argv,timeout=30):
    return subprocess.run(list(map(str,argv)),capture_output=True,text=True,timeout=timeout,cwd=REPO)


def service(unit):
    r=run(['systemctl','show',unit,'-p','ActiveState','-p','MainPID','-p','NRestarts','-p','LoadState'])
    values=dict(line.split('=',1) for line in r.stdout.splitlines() if '=' in line)
    if values.get('LoadState')=='not-found':return {'ActiveState':'inactive','LoadState':'not-found'}
    if r.returncode:raise ValueError('service_inspection_failed')
    return values


def protected_health():
    rows={unit:service(unit) for unit in PROTECTED}
    with urllib.request.urlopen('http://127.0.0.1:8380/health',timeout=5) as response:
        if response.status!=200:raise ValueError('browser_health_failed')
    if any(row.get('ActiveState')!='active' for row in rows.values()):raise ValueError('existing_service_unhealthy')
    return rows


def log_categories(units):
    result={}
    for unit in units:
        if not unit.startswith('lisa-sip-audit-'):continue
        log=run(['journalctl','--no-pager','-o','cat','-u',unit],20)
        if log.returncode:raise ValueError('private_journal_unavailable')
        result[unit]=classify_private_log(log.stdout)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--execute',action='store_true')
    p.add_argument('--authorized-synthetic',action='store_true')
    p.add_argument('--retest-existing',action='store_true',help='Validate existing private files without repairing them')
    p.add_argument('--scenarios',nargs='+',choices=['greeting','refusal','optout','handoff','withdraw_ringing'],
                   default=['greeting','refusal','optout','handoff','withdraw_ringing'])
    a=p.parse_args()
    if sys.platform!='linux' or os.geteuid()!=0:raise SystemExit('Administrator Linux execution required')
    import pwd
    if a.execute and not a.authorized_synthetic:raise SystemExit('Explicit synthetic authorization required')
    def terminate(signum,frame):raise KeyboardInterrupt('private_cycle_terminated')
    signal.signal(signal.SIGTERM,terminate)
    root=Path(a.root).resolve()
    if root.parent!=Path('/var/lib/lisa-sip-lab') or not re.fullmatch('private-[A-Za-z0-9_-]+',root.name):raise SystemExit('Private root required')
    account=pwd.getpwnam('lisa-sip-lab')
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder=root/('comprehensive-'+stamp);folder.mkdir(mode=0o700)
    os.chown(folder,account.pw_uid,account.pw_gid)
    report={'status':'FAIL','baseline':'ce16faf','blockers':[],'scope':'private_loopback_only','vicidial_verified':False,'stages':[]}
    started=[];before=None
    python=REPO/'.venv/bin/python'
    def command(name,args,timeout=300):
        result=run(args,timeout)
        report['stages'].append({'name':name,'returncode':result.returncode})
        return result.returncode==0
    def local(name,script,*args):
        return command(name,['runuser','-u','lisa-sip-lab','--',python,REPO/'scripts'/script,*args])
    try:
        try:before=protected_health();report['protected_before']=before
        except Exception:report['blockers'].append({'reason':'protected_services_not_healthy'})
        for unit in PRIVATE:
            try:
                if service(unit).get('ActiveState') not in {'inactive','failed'}:report['blockers'].append({'reason':'private_service_not_stopped','unit':unit})
            except Exception:report['blockers'].append({'reason':'private_service_inspection_failed','unit':unit})
        for name in ('deepgram','ami'):
            try:
                path=Path('/etc/lisa-sip-lab')/name;stat=path.stat()
                if path.is_symlink() or stat.st_uid!=0 or stat.st_mode&0o077 or not 0<stat.st_size<8192:raise ValueError()
                if name=='ami' and path.read_bytes().strip()!=(root/'ami.secret').read_bytes().strip():raise ValueError()
            except Exception:report['blockers'].append({'reason':'private_credential_metadata_or_ami_mismatch','credential':name})
        repair_option=[] if a.retest_existing else ['--allow-module-repair']
        if not local('aggregate_preflight','sip_lab_preflight.py','--root',root,*repair_option,'--output',folder/'preflight.json'):
            report['blockers'].append({'reason':'comprehensive_preflight_failed','report':'preflight.json'})
        if report['blockers']:return 1
        if not a.execute:
            report['status']='PASS_PREFLIGHT_ONLY';return 0
        if not a.retest_existing:
            if not local('repair','repair_private_sip_modules.py','--root',root,'--apply','--output',folder/'repair.json'):return 1
            if not local('strict_preflight','sip_lab_preflight.py','--root',root,'--output',folder/'preflight-after.json'):return 1
        for role in ('bot','return'):
            unit='lisa-sip-audit-'+role+'-'+stamp
            # Unique transient units: never restart/redefine an existing service.
            started.append(unit+'.service')
            if not command('start_'+role,['systemd-run','--unit='+unit,'--uid=lisa-sip-lab','--gid=lisa-sip-lab',
                '-p','NoNewPrivileges=yes','-p','ProtectSystem=strict','-p','ReadWritePaths='+str(root),
                '-p','ProtectHome=yes','-p','PrivateTmp=yes','-p','UMask=0077',
                '-p','IPAddressDeny=any','-p','IPAddressAllow=localhost',
                '-p','RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6',
                '-p','LimitNOFILE=256','-p','TasksMax=128','-p','MemoryMax=1G','-p','Restart=no',
                '/usr/sbin/asterisk','-f','-C',root/role/'asterisk.conf']):return 1
        if not local('private_native_readiness','check_sip_lab.py','--root',root,'--output',folder/'startup.json'):return 1
        started.append('lisa-sip-lab.service')
        if not command('start_private_gateway',['systemctl','start','lisa-sip-lab.service']):return 1
        # The acceptance runner waits for explicit AMI readiness before enrollment.
        unit='lisa-sip-acceptance-'+stamp
        started.append(unit+'.service')
        if not command('synthetic_acceptance',['systemd-run','--unit='+unit,'--wait','--pipe','--collect',
            '--uid=lisa-sip-lab','--gid=lisa-sip-lab','-p','WorkingDirectory='+str(REPO),
            '-p','LoadCredential=deepgram:/etc/lisa-sip-lab/deepgram',
            '-p','UMask=0077','-p','NoNewPrivileges=yes','-p','ProtectSystem=strict',
            '-p','ReadWritePaths='+str(root),'-p','ProtectHome=yes','-p','PrivateTmp=yes',
            '-p','RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6','-p','MemoryMax=1G','-p','TasksMax=64',
            python,REPO/'scripts/synthetic_sip_acceptance.py','--root',root,'--output',folder/'acceptance','--authorized-synthetic',
            '--scenarios',*a.scenarios],900):return 1
        report['status']='PASS_PRIVATE_LAB_ONLY'
        return 0
    except Exception as exc:
        report['blockers'].append({'reason':'bounded_cycle_failure','error_type':type(exc).__name__})
        return 1
    finally:
        # Always stop the runner first, then private gateway, then the two owned PBXs.
        for unit in reversed(started):
            try:
                result=run(['systemctl','stop',unit])
                state=service(unit).get('ActiveState')
                if state not in {'inactive','failed'}:raise ValueError()
            except Exception:
                report['status']='FAIL_CLEANUP';report['blockers'].append({'reason':'owned_unit_cleanup_unverified','unit':unit})
        try:
            report['private_log_categories']=log_categories(started)
            report['log_review_required']=any(x['errors'] or x['warnings'] for x in report['private_log_categories'].values())
        except Exception:report['log_review_required']=True
        try:
            report['protected_after']=protected_health()
            if before and report['protected_after']!=before:raise ValueError()
        except Exception:
            report['status']='FAIL_EXISTING_SERVICE_HEALTH';report['blockers'].append({'reason':'protected_health_changed_or_unverified'})
        (folder/'cycle.json').write_text(json.dumps(report,indent=2)+'\n')
        print(str(folder/'cycle.json'))
        print(report['status'])
        # Override an earlier success if final cleanup/health failed.
        if report['status'].startswith('FAIL'):raise SystemExit(1)


if __name__=='__main__':raise SystemExit(main())
