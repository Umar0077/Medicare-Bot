"""All discoverable stopped-lab blockers in one sanitized report; no service actions."""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.prepare_sip_lab import generate
from telephony.module_symbols import audit_symbols
from telephony.asterisk_lab import CONFIRMED_MODULE_DIR,classify_version


def audit_configuration(root,module_dir,python,allow_module_repair=False,probe_ports=True):
    root=Path(root).resolve();issues=[];repairable=[]
    def fail(reason,**details):issues.append({'reason':reason,**details})
    if root.parent!=Path('/var/lib/lisa-sip-lab') or not root.name.startswith('private-'):
        if sys.platform=='linux':return {'blockers':[{'reason':'invalid_private_root'}],'repairable':[]}
    secrets={}
    for name in ('sip.secret','ami.secret'):
        try:
            path=root/name;value=path.read_text().strip()
            if path.is_symlink() or not re.fullmatch('[a-f0-9]{48}',value):raise ValueError()
            if sys.platform=='linux' and path.stat().st_mode&0o077:fail('secret_permissions',file=name)
            secrets[name]=value
        except (OSError,ValueError):fail('secret_unreadable_or_invalid',file=name)
    # Render the reviewed templates without contacting providers or starting any process.
    with tempfile.TemporaryDirectory() as temp:
        reference=Path(temp)/'reference'
        generate(reference,module_dir,python)
        for role in ('bot','return'):
            folder=root/role
            for path in (folder,*(folder/n for n in ('run','log','spool','data','db','keys','recordings'))):
                if path.is_symlink() or not path.is_dir() or not os.access(path,os.R_OK|os.W_OK|os.X_OK):
                    fail('private_directory_unusable',file=str(path.relative_to(root)))
                elif sys.platform=='linux' and path.stat().st_mode&0o022:
                    fail('private_directory_writable_by_others',file=str(path.relative_to(root)))
            for expected in (reference/role).rglob('*'):
                if not expected.is_file() or expected.suffix not in {'.conf','.py'}:continue
                relative=expected.relative_to(reference);target=root/relative
                if target.name in {'modules.conf','sorcery.conf','pjproject.conf'} and target.with_name(target.name+'.new').exists():
                    fail('private_staging_file_exists',file=str(relative))
                wanted=expected.read_text().replace(str(reference),str(root))
                for secret,value in secrets.items():wanted=wanted.replace((reference/secret).read_text().strip(),value)
                try:
                    actual=target.read_text()
                    if target.is_symlink():raise ValueError()
                    if actual!=wanted:
                        item={'reason':'private_template_mismatch','file':str(relative)}
                        (repairable if allow_module_repair and target.name in {'modules.conf','sorcery.conf','pjproject.conf'} else issues).append(item)
                    if sys.platform=='linux' and target.stat().st_mode&0o077:fail('private_file_permissions',file=str(relative))
                    if target.suffix=='.py' and not os.access(target,os.X_OK):fail('agi_not_executable',file=str(relative))
                except (OSError,ValueError):
                    item={'reason':'private_file_unreadable','file':str(relative)}
                    (repairable if allow_module_repair and target.name in {'sorcery.conf','pjproject.conf'} else issues).append(item)
    if not os.access(python,os.X_OK):fail('agi_python_not_executable')
    if not os.access(Path(__file__).with_name('sip_lab_agi.py'),os.R_OK):fail('agi_source_unreadable')
    # Exercise the *actual* AGI interpreter's imports, not a shell or an AGI request.
    try:
        result=subprocess.run([python,'-c','import runpy,json,socket; assert hasattr(socket,"AF_UNIX")'],capture_output=True,timeout=10)
        if result.returncode:fail('agi_python_import_failure',returncode=result.returncode)
    except (OSError,subprocess.TimeoutExpired):fail('agi_python_execution_failure')
    # Check all private ports while stopped, including every RTP/RTCP allocation and endpoints.
    if probe_ports:
        for kind,ports in ((socket.SOCK_STREAM,(9025,15038)),(socket.SOCK_DGRAM,(*range(15060,15064),*range(24000,24200),25062,25063))):
            for port in ports:
                try:
                    with socket.socket(socket.AF_INET,kind) as sock:sock.bind(('127.0.0.1',port))
                except OSError:fail('private_port_unavailable',port=port,transport='tcp' if kind==socket.SOCK_STREAM else 'udp')
    return {'blockers':issues,'repairable':repairable,'ports_checked':probe_ports}


def audit_units():
    problems=[];evidence={}
    expected={'User':'lisa-sip-lab','Group':'lisa-sip-lab','NoNewPrivileges':'yes','ProtectSystem':'strict','ProtectHome':'yes',
              'PrivateTmp':'yes','ProtectKernelTunables':'yes','ProtectKernelModules':'yes','ProtectControlGroups':'yes',
              'RestrictSUIDSGID':'yes','LockPersonality':'yes','CapabilityBoundingSet':'','UMask':'0077',
              'LimitNOFILE':'256','TasksMax':'64','MemoryMax':'2147483648'}
    try:
        result=subprocess.run(['systemctl','show','lisa-sip-lab.service',*['--property='+p for p in (*expected,'ActiveState','LoadCredential','ExecStart','RestrictAddressFamilies','Restart')]],capture_output=True,text=True,timeout=10)
        values=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
        if result.returncode:problems.append({'reason':'private_unit_unreadable'})
        for key,value in expected.items():
            evidence[key]=values.get(key)==value
            if not evidence[key]:problems.append({'reason':'private_unit_restriction_mismatch','property':key})
        for key,needles in {'ExecStart':['scripts/sip_lab_service.py','--allow-local-return'],
                             'LoadCredential':['deepgram:/etc/lisa-sip-lab/deepgram','ami:/etc/lisa-sip-lab/ami'],
                             'RestrictAddressFamilies':['AF_UNIX','AF_INET']}.items():
            if not all(n in values.get(key,'') for n in needles):problems.append({'reason':'private_unit_contract_mismatch','property':key})
        if values.get('ActiveState') not in {'inactive','failed'}:problems.append({'reason':'private_gateway_must_be_stopped'})
        if values.get('Restart')!='no':problems.append({'reason':'private_gateway_restart_policy'})
    except (OSError,subprocess.TimeoutExpired):problems.append({'reason':'systemd_inspection_unavailable'})
    return {'blockers':problems,'restriction_checks':evidence}


def audit_assets():
    from telephony.preflight import validate_required_assets
    try:
        validate_required_assets()
        return {'blockers':[],'silero_checksum':'PASS'}
    except Exception:
        return {'blockers':[{'reason':'required_silero_asset_failed'}]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    p.add_argument('--module-dir',default=CONFIRMED_MODULE_DIR)
    p.add_argument('--allow-module-repair',action='store_true')
    args=p.parse_args();os.umask(0o077)
    report={'scope':'stopped_private_lab_only','production_actions':False,'native_startup_verified':False,'blockers':[]}
    # Reserve fresh output before inspection; never overwrite prior failed reports.
    with Path(args.output).open('x') as stream:
        for name,operation in [('dependencies',lambda:audit_symbols(args.module_dir)),
            ('configuration',lambda:audit_configuration(args.root,args.module_dir,sys.executable,args.allow_module_repair)),
            ('systemd',audit_units),('assets',audit_assets)]:
            try:report[name]=operation()
            except Exception as exc:report[name]={'blockers':[{'reason':'audit_failed','error_type':type(exc).__name__}]}
            report['blockers'].extend(dict(section=name,**item) for item in report[name]['blockers'])
        try:
            version=subprocess.run(['/usr/sbin/asterisk','-V'],capture_output=True,text=True,timeout=5)
            report['version']=classify_version(version.stdout+'\n')
            if version.returncode or report['version']['classification']!='supported_version':report['blockers'].append({'reason':'unsupported_asterisk_binary'})
        except (OSError,subprocess.TimeoutExpired):report['blockers'].append({'reason':'asterisk_version_unavailable'})
        if sys.version_info[:2]!=(3,12):report['blockers'].append({'reason':'python_312_required'})
        if sys.platform!='linux' or os.geteuid()==0:report['blockers'].append({'reason':'dedicated_nonroot_linux_required'})
        report['status']='FAIL_COMPREHENSIVE_PREFLIGHT' if report['blockers'] else 'PASS_STOPPED_LAB_PREFLIGHT'
        json.dump(report,stream,indent=2)
    print(report['status']);return int(bool(report['blockers']))


if __name__=='__main__':raise SystemExit(main())
