"""Preflight + narrowly scoped private files repair. Never issues Asterisk actions."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telephony.module_symbols import preflight_symbols
from telephony.asterisk_lab import CONFIRMED_MODULE_DIR,MODULES,StartupError
from scripts.prepare_sip_lab import EXTRA,module_configuration
from scripts.sip_lab_preflight import audit_configuration


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True)
    p.add_argument('--module-dir',default=CONFIRMED_MODULE_DIR)
    p.add_argument('--output',required=True)
    p.add_argument('--apply',action='store_true')
    args=p.parse_args()
    report={}
    try:
        root=Path(args.root).resolve()
        if not str(root).startswith('/var/lib/lisa-sip-lab/private-') or not (root/'sip.secret').is_file():
            raise ValueError('existing_private_lab_required')
        # Collect configuration blockers even when ELF closure also fails.
        from telephony.module_symbols import audit_symbols
        report=audit_symbols(args.module_dir)
        report['configuration']=audit_configuration(root,args.module_dir,sys.executable,True)
        if report['blockers'] or report['configuration']['blockers']:
            raise StartupError('comprehensive_repair_preflight_failed')
        if Path(args.output).exists():
            raise ValueError('fresh_report_required')
        files=[]
        for role in ('bot','return'):
            directory=root/role
            config=(directory/'asterisk.conf').read_text()
            if f'astrundir => {directory}/run' not in config:
                raise ValueError('private_control_directory_mismatch')
            modules=(directory/'modules.conf').read_text()
            if 'autoload=no' not in modules or '#include' in modules:
                raise ValueError('unexpected_module_configuration')
            names=re.findall(r'(?m)^(?:preload|load)\s*=\s*([a-z0-9_]+)\.so\s*$',modules)
            if not set(names)<=set((*MODULES,*EXTRA)):
                raise ValueError('unreviewed_private_modules')
            files.extend([(directory/'modules.conf',module_configuration()),
                          (directory/'stasis.conf','[threadpool]\n; Keep Asterisk 18 defaults.\n'),
                          (directory/'logger.conf','[logfiles]\nconsole => notice,warning,error\n'),
                          (directory/'pjproject.conf','[log_mappings]\ntype=log_mappings\n'),
                          (directory/'sorcery.conf','[res_pjproject]\nlog_mappings=config,pjproject.conf,criteria=type=log_mappings\n')])
        for path,text in files:
            if path.is_symlink() or path.parent.is_symlink() or path.resolve().parent != path.parent:
                raise ValueError('private_symlink_rejected')
            if (path.name!='modules.conf' and path.exists() and path.read_text()!=text
                    and not (path.name=='logger.conf' and path.read_text()=='[logfiles]\nconsole => warning,error\n')):
                raise ValueError('custom_private_configuration_requires_review')
        if args.apply:
            backup=root/('module-backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
            backup.mkdir(mode=0o700)
            report['backup_directory']=backup.name
            for path,text in files:
                if path.exists():
                    saved=backup/(path.parent.name+'-'+path.name)
                    saved.write_bytes(path.read_bytes())
                    saved.chmod(0o600)
            staged=[]
            try:
                for path,text in files:
                    temporary=path.with_name(path.name+'.new')
                    with temporary.open('x') as stream:
                        temporary.chmod(0o600)
                        stream.write(text)
                    staged.append((temporary,path))
                for temporary,path in staged:temporary.replace(path)
            except Exception:
                for temporary,path in staged:
                    saved=backup/(path.parent.name+'-'+path.name)
                    if saved.exists():path.write_bytes(saved.read_bytes());path.chmod(0o600)
                    else:path.unlink(missing_ok=True)
                    temporary.unlink(missing_ok=True)
                report['configuration_rollback_attempted']=True
                raise
        report['files_updated']=args.apply
        report['private_restart_required']=args.apply
        report['production_actions']=False
    except Exception as exc:
        report.update(status='FAIL_PREFLIGHT',error_type=type(exc).__name__,
                details=exc.details if isinstance(exc,StartupError) else {'reason':str(exc) if isinstance(exc,ValueError) else 'inspection_failed'})
    with Path(args.output).open('x') as f:
        json.dump(report,f,indent=2)
    print(report['status'])
    return 1 if report['status']=='FAIL_PREFLIGHT' else 0


if __name__=='__main__':
    raise SystemExit(main())
