"""Read-only installed ELF dependency check; never dlopen into a PBX/process."""
import hashlib
from pathlib import Path
import re
import subprocess
from .asterisk_lab import MODULES, module_path, StartupError


def symbols(text):
    defined, required = set(), set()
    for line in text.splitlines():
        fields=line.split()
        if len(fields)<2:
            continue
        name, kind=fields[:2]
        name=name.split('@')[0]
        if kind=='U':
            required.add(name)
        elif kind.upper() in {'T','D','B','R','W','V','I','A'} and kind not in {'w','v'}:
            defined.add(name)
    return defined, required


def unresolved(core, objects):
    """Detect Asterisk API imports not exported by core/dependencies/allowlist."""
    available=set(core)
    for exported, _ in objects.values():
        available.update(exported)
    return {name: sorted(s for s in imports if re.match(r'(?:__)?(?:ast_|ao2_|stasis_)',s) and s not in available)
            for name, (_, imports) in objects.items() if any(re.match(r'(?:__)?(?:ast_|ao2_|stasis_)',s) and s not in available for s in imports)}


def preflight_symbols(directory, executable='/usr/sbin/asterisk'):
    from scripts.prepare_sip_lab import EXTRA
    directory=module_path(str(directory))
    def run(argv):
        result=subprocess.run(argv,capture_output=True,text=True,timeout=10)
        if result.returncode:
            raise StartupError('symbol_inspection_failed', tool=Path(argv[0]).name)
        return result.stdout
    def inspect(path):
        return symbols(run(['nm','-D','--format=posix',str(path)]))
    core,_=inspect(executable)
    objects={}
    libraries=set()
    hashes={}
    for name in (*MODULES,*EXTRA):
        path=module_path(str(directory/(name+'.so')))
        try:
            hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            raise StartupError('module_unreadable', module=name) from None
        linked=run(['ldd',str(path)])
        if 'not found' in linked:
            raise StartupError('shared_library_missing',module=name)
        libraries.update(re.findall(r'(?:=>\s+|^\s*)(/[^\s]+)',linked,re.M))
        objects[name]=inspect(path)
    for library in libraries:
        core.update(inspect(library)[0])
    missing=unresolved(core,objects)
    if missing:
        raise StartupError('unresolved_asterisk_symbols',missing=missing)
    # Explicitly establish the installed export behind the observed Ubuntu error.
    if 'ast_sockaddr_to_pj_sockaddr' not in objects['res_pjproject'][0]:
        raise StartupError('pjproject_export_missing',symbol='ast_sockaddr_to_pj_sockaddr')
    return {'status':'PASS_STATIC_SYMBOL_PREFLIGHT','module_sha256':hashes,
            'prerequisite_order':['res_sorcery_config','res_pjproject','res_rtp_asterisk'],
            'runtime_initialization_verified':False}
