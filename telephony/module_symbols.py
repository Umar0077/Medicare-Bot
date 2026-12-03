"""Aggregate installed ELF inspection. Never loads a module or contacts a PBX."""
import hashlib
from pathlib import Path
import re
import subprocess
from .asterisk_lab import module_path, StartupError
from .sip_dependencies import ORDER, REQUIRES, BUILTINS


def symbols(text):
    defined, required = set(), set()
    for line in text.splitlines():
        fields=line.split()
        if len(fields)<2: continue
        name, kind=fields[:2]
        name=name.split('@')[0]
        if kind=='U': required.add(name)
        elif kind in {'T','D','B','R','W','V','I','i','A','G','S','u'}: defined.add(name)
    return defined, required


def unresolved(core, objects):
    available=set(core).union(*(v[0] for v in objects.values()))
    return {name:sorted(imports-available) for name,(_,imports) in objects.items() if imports-available}


def audit_symbols(directory, executable='/usr/sbin/asterisk'):
    report={'status':'FAIL_STATIC_SYMBOL_PREFLIGHT','blockers':[], 'modules':{},
            'load_order':list(ORDER),'declared_dependencies':REQUIRES,
            'built_in_requirements':list(BUILTINS),'runtime_initialization_verified':False,
            'suggested_modules_not_loaded':{},'module_sha256':{}}
    problems=report['blockers']
    def problem(code,**details): problems.append({'reason':code,**details})
    try: directory=module_path(str(directory))
    except StartupError as exc:
        problem(**{'code':exc.details['reason']}); return report
    def run(argv,owner):
        try:
            result=subprocess.run(argv,capture_output=True,text=True,timeout=15)
            if result.returncode:
                problem('inspection_command_failed',module=owner,tool=Path(argv[0]).name,returncode=result.returncode)
                return ''
            return result.stdout
        except (OSError,subprocess.TimeoutExpired):
            problem('inspection_tool_unavailable_or_timeout',module=owner,tool=Path(argv[0]).name)
            return ''
    cache={}; libraries=set()
    def inspect(path,name):
        if str(path) in cache: return cache[str(path)]
        try: data=Path(path).read_bytes()
        except OSError:
            problem('binary_unreadable',module=name); return set(),set()
        if name in ORDER: report['module_sha256'][name]=hashlib.sha256(data).hexdigest()
        result=symbols(run(['nm','-D','--format=posix',str(path)],name))
        cache[str(path)]=result
        return result
    def linked(path,name):
        output=run(['ldd',str(path)],name)
        missing=re.findall(r'^\s*(\S+)\s+=>\s+not found',output,re.M)
        if missing: problem('shared_libraries_missing',module=name,libraries=missing)
        return set(re.findall(r'(?:=>\s+|^\s*)(/[^\s]+)',output,re.M))
    core=inspect(executable,'asterisk')[0]
    libraries.update(linked(executable,'asterisk'))
    objects={}
    for name in ORDER:
        try:path=module_path(str(directory/(name+'.so')))
        except StartupError:
            problem('module_path_forbidden',module=name);objects[name]=(set(),set());continue
        objects[name]=inspect(path,name)
        if Path(path).is_file(): libraries.update(linked(path,name))
    for library in sorted(libraries): core.update(inspect(library,Path(library).name)[0])
    missing=unresolved(core,objects)
    providers={}
    for name,(exports,_) in objects.items():
        for symbol in exports: providers.setdefault(symbol,[]).append(name)
    for name,(_,imports) in objects.items():
        edges={s:providers[s] for s in sorted(imports-core) if s in providers}
        report['modules'][name]={'strong_imports':len(imports),'module_symbol_providers':edges,
                                'unresolved':missing.get(name,[])}
    for name,imports in missing.items(): problem('unresolved_symbols',module=name,symbols=imports)
    # Inspect installed candidates only to explain all unresolved module imports.
    # Recursively follow candidate imports, never expand the executable allowlist.
    if missing:
        candidates={}
        for path in sorted(Path(directory).glob('*.so')):
            if path.stem in objects: continue
            try:module_path(str(path))
            except StartupError:continue
            # Failed unrelated candidate inspection is diagnostic, not a new required dependency.
            before=len(problems)
            exports,imports=inspect(path,path.stem)
            del problems[before:]
            candidates[path.stem]=(exports,imports)
        outstanding=set().union(*map(set,missing.values()))
        seen=set()
        while outstanding:
            next_symbols=set()
            for symbol in sorted(outstanding-seen):
                found=[name for name,(exports,_) in candidates.items() if symbol in exports]
                report['suggested_modules_not_loaded'][symbol]=found
                for name in found:
                    next_symbols.update(candidates[name][1]-core-set(providers))
            seen.update(outstanding)
            outstanding=next_symbols-seen
    if 'ast_sockaddr_to_pj_sockaddr' not in objects['res_pjproject'][0]:
        problem('pjproject_export_missing')
    for name,deps in REQUIRES.items():
        for dep in deps:
            if dep not in BUILTINS and ORDER.index(dep)>=ORDER.index(name):
                problem('dependency_order_invalid',module=name,dependency=dep)
    report['status']='FAIL_STATIC_SYMBOL_PREFLIGHT' if problems else 'PASS_STATIC_SYMBOL_PREFLIGHT'
    return report


def preflight_symbols(directory, executable='/usr/sbin/asterisk'):
    report=audit_symbols(directory,executable)
    if report['blockers']: raise StartupError('dependency_audit_failed',report=report)
    return report
