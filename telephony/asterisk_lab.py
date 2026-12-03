"""Preflight for the private acceptance PBX. Never contacts the production PBX."""
import os
from pathlib import Path, PurePosixPath
import re
import socket
import subprocess
import asyncio

CONFIRMED_MODULE_DIR = '/usr/lib/x86_64-linux-gnu/asterisk/modules'
MODULES = ('res_timing_timerfd', 'format_sln', 'format_wav', 'bridge_simple',
           'app_playback', 'app_mixmonitor', 'res_audiosocket', 'app_audiosocket',
           'pbx_config', 'res_clioriginate')


class StartupError(RuntimeError):
    def __init__(self, code, **details):
        super().__init__(code)
        self.details = {'reason': code, **details}


def classify_version(text):
    """Only a delimited version token is evidence; a socket/banner is not."""
    match = re.search(r'(?m)^Asterisk (\d+\.\d+\.\d+(?:[~+_-][A-Za-z0-9.+~_-]+)?)(?=[ \t]|\r?\n)', text)
    if match:
        token = match.group(1)
        supported = bool(re.fullmatch(r'18\.10\.0(?:[~+_-][A-Za-z0-9.+~_-]+)?', token))
        return {'classification': 'supported_version' if supported else 'unsupported_version',
                'version': token[:128]}
    if not text.strip():
        kind = 'empty_response'
    elif 'no such command' in text.lower():
        kind = 'command_unavailable'
    elif 'unable to connect' in text.lower():
        kind = 'connection_unavailable'
    elif 'Asterisk ' in text:
        kind = 'incomplete_version_response'
    else:
        kind = 'unrecognized_response'
    return {'classification': kind}


def module_running(text, module):
    # Match Use Count / Status, not 'Running' in a description or 'Not Running'.
    return bool(re.search(r'^'+re.escape(module)+r'\.so[ \t]+.*[ \t]+\d+[ \t]+Running(?:[ \t]+\S+)?[ \t]*\r?$', text, re.M))


def no_active_channels(text):
    return bool(re.search(r'^0 active channels[ \t]*\r?$', text, re.M))


async def validate_startup(process, root, module_dir, cli, report):
    """One bounded readiness + configuration barrier for both execution modes."""
    observations = report.setdefault('startup_cli', [])
    report['startup_cli_attempts'] = 0
    def observe(operation, classification, exit_code, **details):
        report['startup_cli_attempts'] += 1
        observations.append({'operation': operation, 'classification': classification,
                             'cli_exit_code': exit_code, **details})
        if len(observations) > 32:
            del observations[16]  # Preserve first 16 plus most recent 16.

    async def query(operation):
        if process.returncode is not None:
            raise StartupError('private_asterisk_exited', child_exit_code=process.returncode)
        try:
            text = await cli(root/'asterisk.conf', operation)
        except TimeoutError:
            observe(operation, 'cli_timeout', None)
            return None
        except StartupError as exc:
            if exc.details['reason'] != 'private_cli_failed':
                raise
            observe(operation, 'cli_nonzero_exit', exc.details.get('cli_exit_code'))
            return None
        if process.returncode is not None:
            raise StartupError('private_asterisk_exited', child_exit_code=process.returncode)
        return text

    try:
        # The existing 15-second startup budget includes transient CLI retries and
        # the configuration barrier. No additional per-stage readiness deadline.
        async with asyncio.timeout(15):
            while True:
                if process.returncode is not None:
                    raise StartupError('private_asterisk_exited', child_exit_code=process.returncode)
                if not (root/'run/asterisk.ctl').exists():
                    await asyncio.sleep(.1)
                    continue
                text = await query('core show version')
                if text is None:
                    await asyncio.sleep(.1)
                    continue
                result = classify_version(text)
                observe('core show version', result['classification'], 0,
                        **({'version': result['version']} if 'version' in result else {}))
                if result['classification'] == 'unsupported_version':
                    raise StartupError('private_asterisk_version_mismatch', version=result['version'])
                if result['classification'] != 'supported_version':
                    await asyncio.sleep(.1)
                    continue
                report['asterisk_version'] = result['version']
                report['stage'] = 'private_configuration_validation'
                checks = [('core show settings', lambda s: module_dir in s and str(root/'run') in s)]
                checks.extend((f'module show like {m}.so',
                               lambda s, m=m: module_running(s, m)) for m in MODULES)
                checks.extend((('dialplan show 79791@lab-ingress', lambda s: 'AudioSocket(' in s),
                               ('dialplan show 25003@lab-closer', lambda s: 'Playback(' in s)))
                incomplete = []
                for operation, valid in checks:
                    text = await query(operation)
                    if text is None:
                        incomplete.append(operation)
                    else:
                        passed = valid(text)
                        observe(operation, 'validated' if passed else 'configuration_not_ready', 0)
                        if not passed:
                            incomplete.append(operation)
                report['startup_pending_checks'] = incomplete
                if not incomplete:
                    return
                # Missing/unloaded required modules or invalid routes remain a
                # failure if unresolved at the SAME startup deadline.
                await asyncio.sleep(.1)
    except TimeoutError:
        raise StartupError('private_startup_deadline_exceeded',
                           pending_checks=report.get('startup_pending_checks', ['core show version'])) from None


async def stop_private(process, evidence=None):
    """Record signals we actually send; -9 alone cannot establish an OOM cause."""
    if evidence is None:
        evidence = {}
    evidence.update(exit_before_cleanup=process.returncode if process else None,
                    sigterm_sent=False, sigkill_sent=False, final_exit_code=None,
                    exit_attribution='not_started')
    if process:
        try:
            if process.returncode is None:
                process.terminate()
                evidence['sigterm_sent'] = True
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    # Recheck to avoid attributing an already observed exit to us.
                    if process.returncode is None:
                        process.kill()
                        evidence['sigkill_sent'] = True
                    await asyncio.wait_for(process.wait(), 5)
        except ProcessLookupError:
            await asyncio.wait_for(process.wait(), 5)
        finally:
            evidence['final_exit_code'] = process.returncode
            evidence['exit_attribution'] = ('runner_sigkill_sent' if evidence['sigkill_sent'] else
                'runner_sigterm_sent' if evidence['sigterm_sent'] else
                'unexpected_exit_before_cleanup' if process.returncode is not None else 'cleanup_failed')
    return evidence


def module_path(value):
    path = PurePosixPath(value)
    if not path.is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(path)):
        raise StartupError('invalid_module_directory')
    try:
        path = Path(value).resolve() if os.name != 'nt' else path
    except OSError as exc:
        raise StartupError('module_directory_resolution_failed', errno=exc.errno) from None
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(path)):
        raise StartupError('invalid_resolved_module_directory')
    if path == PurePosixPath('/opt/ast-build-out') or PurePosixPath('/opt/ast-build-out') in path.parents:
        raise StartupError('alternative_build_artifacts_forbidden')
    return path


def validate_modules(value):
    """Run as the real non-root test UID, against trusted installed modules only."""
    path = module_path(value)
    for parent in reversed((path, *path.parents)):
        if not parent.is_dir() or not os.access(parent, os.X_OK):
            raise StartupError('module_directory_missing_or_not_traversable', directory=str(parent))
    for name in MODULES:
        file = path / (name+'.so')
        module_path(str(file))  # Reject symlinks into the excluded build tree too.
        try:
            with file.open('rb') as stream:
                if stream.read(4) != b'\x7fELF':
                    raise StartupError('module_not_elf', module=file.name)
        except OSError as exc:
            raise StartupError('module_missing_or_unreadable', module=file.name, errno=exc.errno) from None
        try:
            result = subprocess.run(['/usr/bin/ldd', str(file)], capture_output=True,
                                    text=True, timeout=8, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
        except (OSError, subprocess.TimeoutExpired):
            raise StartupError('dependency_inspection_failed', module=file.name) from None
        missing = re.findall(r'^\s*([A-Za-z0-9_.+-]+)\s+=>\s+not found', result.stdout, re.M)
        if '/opt/ast-build-out/' in result.stdout:
            raise StartupError('alternative_dependency_artifacts_forbidden', module=file.name)
        if missing or result.returncode:
            raise StartupError('module_dependencies_unavailable', module=file.name,
                               missing_libraries=missing, inspector_exit_code=result.returncode)
    return {'module_directory': str(path), 'modules_checked': [m+'.so' for m in MODULES],
            'dependency_check': 'PASS'}


def validate_private_directories(root):
    """Exercise actual writes and UNIX bind under the private tree, not chmod fixes."""
    for name in ('run', 'log', 'spool', 'data', 'db', 'keys'):
        directory = root/name
        try:
            with (directory/'.write-probe').open('xb') as stream:
                stream.write(b'private lab')
            (directory/'.write-probe').unlink()
        except OSError as exc:
            raise StartupError('private_directory_not_writable', directory=name, errno=exc.errno) from None
    probe = root/'run/preflight.sock'
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.bind(str(probe))
    except OSError as exc:
        raise StartupError('private_control_socket_bind_failed', errno=exc.errno) from None
    finally:
        probe.unlink(missing_ok=True)


def diagnostic_summary(path):
    """Preserve categories/module names only; never copy arbitrary log text/UUIDs."""
    try:
        if not path.exists():
            return {'log_present': False}
        with path.open('rb') as stream:
            stream.seek(max(0, path.stat().st_size-32768))
            text = stream.read(32768).decode(errors='replace').lower()
    except OSError as exc:
        return {'log_present': False, 'inspection_errno': exc.errno}
    tags = ('permission denied', 'no such file', 'undefined symbol',
            'error loading', 'unable to load', 'cannot open',
            'address already in use', 'parse error', 'failed')
    categories = [tag for tag in tags if tag in text]
    configs = ('asterisk.conf', 'modules.conf', 'extensions.conf', 'logger.conf',
               'manager.conf', 'http.conf', 'cdr.conf', 'cel.conf', 'rtp.conf', 'features.conf',
               'indications.conf', 'codecs.conf', 'acl.conf', 'dnsmgr.conf', 'extconfig.conf', 'udptl.conf')
    sources = ('loader.c', 'asterisk.c', 'config.c', 'pbx_config.c', 'logger.c', 'cdr.c', 'cel.c',
               'indications.c', 'acl.c', 'dnsmgr.c', 'features_config.c', 'stasis.c',
               'app_audiosocket.c', 'res_audiosocket.c')
    warnings = []
    for line in text.splitlines():
        found = [tag for tag in tags if tag in line]
        severity = 'error' if re.search(r'\berror\b', line) else 'warning' if re.search(r'\bwarning\b', line) else 'diagnostic'
        if not found and severity == 'diagnostic':
            continue
        warnings.append({'severity': severity, 'categories': found,
                         'media_failure_kind': ('channel_write_failed' if 'failed to forward frame to channel' in line else
                             'socket_receive_failed' if 'failed to receive frame from audiosocket' in line else
                             'socket_send_failed' if 'failed to forward channel frame' in line else None),
                         'required_modules': [m+'.so' for m in MODULES if m+'.so' in line],
                         'config_files': [name for name in configs if name in line],
                         'source_files': [name for name in sources if name in line]})
    return {'log_present': True, 'categories': categories,
            'mentioned_modules': [m+'.so' for m in MODULES if m+'.so' in text],
            'warning_records': warnings[-32:], 'warning_count_in_tail': len(warnings),
            'warnings_require_review': bool(warnings)}
