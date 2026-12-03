"""Read-only, allowlisted private SIP evidence. No raw headers or log messages exported."""
import re
from pathlib import Path

PEERS=(('return','LAB_PARTICIPANT',15062,'lab-call'),
       ('return','LAB_BOT',15060,'lab-closer'),
       ('return','LAB_CLOSER',15063,'lab-deny'),
       ('bot','LAB_RETURN',15061,'lab-ingress'))


def peer_summary(text,name,port,context):
    def field(key):
        match=re.search(r'^\s*'+re.escape(key)+r'\s*:\s*([^\r\n]*)',text,re.M)
        return match[1].strip() if match else None
    return {'peer_found':field('* Name')==name,
            'expected_address_match':field('Addr->IP')==f'127.0.0.1:{port}',
            'expected_context_match':field('Context')==context,
            'udp_primary':field('Prim.Transp.')=='UDP',
            'udp_only':field('Allowed.Trsp')=='UDP',
            'secret_set':field('Secret')=='<Set>',
            'remote_secret_set':field('Remote Secret')=='<Set>',
            'raw_cli_not_exported':True}


async def private_peer_evidence(root):
    from scripts.verify_native_asterisk import command
    root=Path(root).resolve();report={}
    if root.parent!=Path('/var/lib/lisa-sip-lab') or not root.name.startswith('private-'):
        return {'inspection':'private_root_required'}
    for role,name,port,context in PEERS:
        try:
            config=root/role/'asterisk.conf'
            source=config.read_text()
            if f'astrundir => {root/role}/run' not in source or '#include' in source:
                raise ValueError('private_control_directory_required')
            text=await command(config,'sip show peer '+name)
            report[role+'/'+name]=peer_summary(text,name,port,context)
        except Exception:
            report[role+'/'+name]={'inspection':'unavailable','raw_cli_not_exported':True}
    for role in ('bot','return'):
        try:
            text=(root/role/'logger.conf').read_text()
            match=re.search(r'^\s*console\s*=>\s*([^\r\n]*)',text,re.M)
            report[role+'/logger']={'notice_enabled':bool(match and 'notice' in match[1].split(','))}
        except OSError:report[role+'/logger']={'inspection':'unavailable'}
    return report


def classify_private_log(text):
    result={'undefined_symbol':0,'load_failure':0,'configuration_load_failure':0,
            'warnings':0,'errors':0,'findings':[],'module_names':[],
            'raw_log_not_exported':True,'legacy_load_pattern_matches':0}
    result['lines_inspected']=len(text.splitlines())
    result['agi_stages'] = [stage for stage in ('environment','initialized','claim','admitted')
                            if re.search(r'\bLISA_AGI_STAGE '+stage+r'\b',text)]
    result['agi_denied'] = 'Isolated AGI denied' in text
    # Report native reason codes, never the From header embedded in the NOTICE.
    result['invite_auth_failure_codes'] = [int(code) for code in re.findall(
        r'Failed to authenticate device [^\r\n]* for INVITE, code = (-?\d{1,3})\b', text)[:64]]
    result['stasis_configuration_missing'] = bool(re.search(
        r"Unable to load config file 'stasis\.conf'", text))
    result['journal_entries_present']=bool(text.strip() and text.strip()!='-- No entries --')
    modules=set()
    for number,line in enumerate(text.splitlines(),1):
        # Separate severity/source from message: ERROR ... loader.c isn't a load failure.
        result['legacy_load_pattern_matches']+=len(re.findall(r'(?:unable|failed|error).*?load',line,re.I))
        severity=re.search(r'\b(WARNING|ERROR)\b',line)
        if severity:result['warnings' if severity[1]=='WARNING' else 'errors']+=1
        source=re.search(r'\b([a-z][a-z0-9_]*\.c):(\d+)\b',line)
        message=line[source.end():] if source else line
        undefined='undefined symbol' in message.lower()
        module_match=re.search(r'\b(?:unable|failed|error)\s+(?:to\s+load|loading)\s+(?:(?:required|dynamic)\s+)?module\b|\bmodule\b[^\r\n]*\b(?:could not be loaded|declined to load|failed to load)\b|\bmodules?\s+(?:failed|declined)\s+to\s+load\b',message,re.I)
        config_match=re.search(r'\b(?:unable|failed|error)\s+(?:to\s+(?:load|open)|loading|opening)\s+(?:the\s+)?(?:config(?:uration)?\s+)?file\b',message,re.I)
        if undefined:result['undefined_symbol']+=1
        if module_match:result['load_failure']+=1
        if config_match:result['configuration_load_failure']+=1
        if severity or undefined or module_match or config_match:
            names=re.findall(r'\b((?:res|app|chan|codec|format|bridge|pbx)_[a-z0-9_]+)\.so\b',message)
            modules.update(names)
            if len(result['findings'])<64:
                result['findings'].append({'journal_line':number,'severity':severity[1] if severity else 'unclassified',
                    'source':source[1] if source else 'unknown','source_line':int(source[2]) if source else None,
                    'category':'undefined_symbol' if undefined else 'module_load_failure' if module_match else 'configuration_load_failure' if config_match else 'unclassified_warning_or_error'})
    result['module_names']=sorted(modules)
    return result
