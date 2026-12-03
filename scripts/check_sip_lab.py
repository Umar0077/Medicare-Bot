"""Read-only readiness of explicitly named private PBXs; never uses host socket."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.verify_native_asterisk import command
from scripts.prepare_sip_lab import EXTRA
from telephony.asterisk_lab import classify_version, module_running, MODULES, StartupError


async def check(root, report=None):
    root=root.resolve()
    if root==Path('/etc/asterisk') or not (root/'sip.secret').is_file():
        raise ValueError('generated_private_root_required')
    if report is None:
        report={}
    report.update(native_calls_executed=False,production_modified=False,instances={})
    for role,extension,context in [('bot','79791','lab-ingress'),('return','25003','lab-closer')]:
        config=root/role/'asterisk.conf'
        report['failed_stage']=role+'_configuration'
        # Validate the configured control socket belongs under this private root.
        text=config.read_text()
        if f'astrundir => {root/role}/run' not in text:
            raise ValueError('unexpected_private_control_directory')
        async with asyncio.timeout(15):
            report['failed_stage']=role+'_version'
            while True:
                try:
                    version=classify_version(await command(config,'core show version'))
                    if version['classification']=='unsupported_version':
                        raise ValueError('unsupported_private_asterisk_version')
                    if version['classification']=='supported_version':
                        break
                except (OSError,TimeoutError):
                    pass
                except StartupError as exc:
                    if exc.details.get('reason')!='private_cli_failed':
                        raise
                await asyncio.sleep(.1)
        report['instances'][role]={'version':version['version'],'module_checks':[]}
        for module in (*MODULES,*EXTRA):
            report['failed_stage']=role+'_module_'+module
            running=module_running(await command(config,'module show like '+module+'.so'),module)
            report['instances'][role]['module_checks'].append({'module':module,'running':running})
            if not running:
                raise ValueError('required_private_module_not_running:'+module)
        dialplan=await command(config,f'dialplan show {extension}@{context}')
        report['failed_stage']=role+'_dialplan'
        required='AGI(lisa_agi.py,claim)' if role=='bot' else 'Dial(SIP/LAB_CLOSER,20)'
        if required not in dialplan:
            raise ValueError('private_route_missing')
        report['instances'][role].update(modules='PASS',route='PASS')
    report['status']='PASS_PRIVATE_STARTUP_ONLY'
    report.pop('failed_stage',None)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    report={}
    try:
        report=asyncio.run(check(Path(args.root),report))
    except Exception as exc:
        report.update({'status':'FAIL_PRIVATE_STARTUP','error_type':type(exc).__name__,
                'reason':exc.details.get('reason') if isinstance(exc,StartupError) else
                    str(exc) if isinstance(exc,ValueError) else 'private_readiness_timeout_or_failure'})
    with Path(args.output).open('x') as stream:
        json.dump(report,stream,indent=2)
    print(report['status'])
    return 0 if report['status']=='PASS_PRIVATE_STARTUP_ONLY' else 1


if __name__=='__main__':
    raise SystemExit(main())
