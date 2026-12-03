"""Preflight for the private acceptance PBX. Never contacts the production PBX."""
import os
from pathlib import Path, PurePosixPath
import re
import socket
import subprocess

CONFIRMED_MODULE_DIR = '/usr/lib/x86_64-linux-gnu/asterisk/modules'
MODULES = ('res_timing_timerfd', 'format_sln', 'format_wav', 'bridge_simple',
           'app_playback', 'app_mixmonitor', 'res_audiosocket', 'app_audiosocket',
           'pbx_config', 'res_clioriginate')


class StartupError(RuntimeError):
    def __init__(self, code, **details):
        super().__init__(code)
        self.details = {'reason': code, **details}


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
    categories = [tag for tag in ('permission denied', 'no such file', 'undefined symbol',
                                  'error loading', 'unable to load', 'cannot open',
                                  'address already in use', 'parse error', 'failed') if tag in text]
    return {'log_present': True, 'categories': categories,
            'mentioned_modules': [m+'.so' for m in MODULES if m+'.so' in text]}
