"""Aggregate private CLI readiness. Never uses the production control socket."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.verify_native_asterisk import command
from telephony.sip_dependencies import ORDER, BUILTINS
from telephony.asterisk_lab import classify_version,module_running,StartupError


def translation_path(text,source,destination):
    match=re.search(r'^\s*'+re.escape(source)+r':8000\s+To\s+'+re.escape(destination)+r':8000\s*:\s*([^\r\n]+)',text,re.M)
    return bool(match and '->' in match[1] and 'No Translation Path' not in match[1])


async def check(root,report=None):
    root=root.resolve()
    if root==Path('/etc/asterisk') or not (root/'sip.secret').is_file():
        raise ValueError('generated_private_root_required')
    if report is None: report={}
    report.update(native_calls_executed=False,production_modified=False,instances={},blockers=[])
    def fail(stage,reason): report['blockers'].append({'stage':stage,'reason':reason})
    for role in ('bot','return'):
        config=root/role/'asterisk.conf'
        entry=report['instances'][role]={'module_checks':[],'checks':{}}
        try:
            text=config.read_text()
            if f'astrundir => {root/role}/run' not in text or '#include' in text:
                raise ValueError('unexpected_private_control_directory')
        except (OSError,ValueError):
            fail(role+'_configuration','unexpected_private_control_directory');continue
        try:
            async with asyncio.timeout(15):
                while True:
                    try:
                        version=classify_version(await command(config,'core show version'))
                        entry['version_classification']=version['classification']
                        if version['classification']=='unsupported_version':
                            raise ValueError('unsupported_private_asterisk_version')
                        if version['classification']=='supported_version':break
                    except (OSError,TimeoutError,StartupError):pass
                    await asyncio.sleep(.1)
                entry['version']=version['version']
                # CLI socket existence alone is not an initialization barrier.
                boot=await command(config,'core waitfullybooted')
                if 'No such command' in boot:raise ValueError('private_boot_barrier_unavailable')
        except (OSError,TimeoutError,StartupError,ValueError) as exc:
            fail(role+'_version',str(exc) if isinstance(exc,ValueError) else 'private_readiness_timeout_or_failure');continue
        for module in ORDER:
            try: running=module_running(await command(config,'module show like '+module+'.so'),module)
            except (OSError,TimeoutError,StartupError):running=False
            entry['module_checks'].append({'module':module,'running':running})
            if not running:fail(role+'_module_'+module,'required_private_module_not_running:'+module)
        checks={
            'builtin_'+m:('module show like '+m,lambda s,m=m:bool(re.search(r'^'+m+r'(?:\.so)?\s+.*\s\d+\s+Running(?:\s+\S+)?\s*$',s,re.M))) for m in BUILTINS}
        checks.update({
            'channels_idle':('core show channels',lambda s:bool(re.search(r'^0 active channels\s*$',s,re.M))),
        })
        for source,destination in (('ulaw','slin'),('slin','ulaw'),('alaw','slin'),('slin','alaw')):
            checks[source+'_to_'+destination]=(f'core show translation paths {source} 8000',
                lambda s,src=source,dst=destination:translation_path(s,src,dst))
        routes= [('79791','lab-ingress','AGI(lisa_agi.py,claim)'),('79791','lab-ingress','Dial(SIP/LAB_RETURN/25003,20)')] if role=='bot' else [('79791','lab-call','Dial(SIP/LAB_BOT/79791,20)'),('25003','lab-closer','Dial(SIP/LAB_CLOSER,20)')]
        for i,(extension,context,required) in enumerate(routes):
            checks['route_'+str(i)]=(f'dialplan show {extension}@{context}',lambda s,r=required:r in s)
        for name,(operation,valid) in checks.items():
            try: passed=valid(await command(config,operation))
            except (OSError,TimeoutError,StartupError):passed=False
            entry['checks'][name]=passed
            if not passed:fail(role+'_'+name,'private_check_failed:'+name)
    if report['blockers']:
        report['status']='FAIL_PRIVATE_STARTUP'
        report['failed_stage']=report['blockers'][0]['stage']
        raise ValueError(report['blockers'][0]['reason'])
    report['status']='PASS_PRIVATE_STARTUP_ONLY'
    report.pop('failed_stage',None)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    args=p.parse_args();report={}
    try: asyncio.run(check(Path(args.root),report))
    except Exception as exc:
        report.update(status='FAIL_PRIVATE_STARTUP',error_type=type(exc).__name__)
    with Path(args.output).open('x') as stream:json.dump(report,stream,indent=2)
    print(report['status']);return int(report['status']!='PASS_PRIVATE_STARTUP_ONLY')


if __name__=='__main__':raise SystemExit(main())
