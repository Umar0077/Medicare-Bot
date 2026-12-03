"""Read-only, stdlib-only Lisa routing evidence; no calls, reloads or credentials exported."""
import glob
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

EXTENSIONS=('79791','77777','25003','25002')
UNITS=('asterisk.service','medicare-telephone-gateway.service','medicare-voicebot-lab.service')
SAFE_NAME=re.compile(r'[A-Za-z0-9_.-]{1,96}')
SIP_FIELDS={'type','host','port','context','transport','bindaddr','bindport','allowguest',
    'allow','disallow','directmedia','directrtpsetup','nat','insecure','deny','permit','qualify','dtmfmode'}
AUTH_FIELDS={'secret','remotesecret','md5secret','auth','register','defaultuser','username'}


def matches(pattern, number):
    if '/' in pattern: pattern=pattern.split('/',1)[0]
    if not pattern.startswith('_'): return pattern==number
    expression='';i=1
    while i<len(pattern):
        char=pattern[i]
        if char=='[':
            end=pattern.find(']',i+1)
            if end<0 or not re.fullmatch('[0-9-]+',pattern[i+1:end]):return False
            expression+=pattern[i:end+1];i=end
        elif char=='-':pass
        else:expression+={'X':'[0-9]','Z':'[1-9]','N':'[2-9]','.':'.+','!':'.*'}.get(char,re.escape(char))
        i+=1
    try:return re.fullmatch(expression,number) is not None
    except re.error:return False


def action_summary(text):
    """Never echo raw arguments: Set, NoOp, AGI and SIP URIs may contain secrets."""
    match=re.match(r'\s*([A-Za-z][A-Za-z0-9_]*)\((.*)\)\s*$',text)
    if not match:return {'application':'unparsed','arguments_omitted':True}
    app,args=match.groups();row={'application':app,'arguments_omitted':True}
    if app.lower()=='tryexec':row['nested']=action_summary(args)
    if app.lower() in {'goto','gotoif','gosub','dial'}:
        row['extension_references']=[ext for ext in EXTENSIONS if re.search(r'(?<![0-9])'+ext+r'(?![0-9])',args)]
    if app.lower() in {'goto','gosub'}:
        destination=args.split('(',1)[0].split(',')
        if len(destination)==3 and SAFE_NAME.fullmatch(destination[0]):row['destination_context']=destination[0]
    if app.lower()=='gotoif' and '?' in args:
        row['destination_contexts']=[]
        for branch in args.split('?',1)[1].split(':'):
            destination=branch.split(',')
            if len(destination)==3 and SAFE_NAME.fullmatch(destination[0]):row['destination_contexts'].append(destination[0])
    if app.lower()=='audiosocket':
        parts=args.split(',')
        if len(parts)==2 and re.fullmatch(r'(?:127\.0\.0\.1|[0-9.]{7,15}):[0-9]{2,5}',parts[1].strip()):
            row['media_endpoint']=parts[1].strip()
        row['uuid_omitted']=True
    if app.lower()=='agi':
        script=args.split(',',1)[0]
        if re.fullmatch(r'[A-Za-z0-9_./-]+\.py',script):row['script']=Path(script).name
    if app.lower()=='dial':
        peer=re.match(r'(SIP|PJSIP)/([A-Za-z0-9_.-]+)(?:/|,|$)',args)
        if peer:row['technology'],row['peer']=peer.groups()
    return row


def configuration_snapshot(directory):
    directory=Path(directory).resolve()
    report={'files':[],'file_includes':[],'context_includes':[],'peers':[],
            'routes':[],'gaps':[],'context_names':[]}
    seen=set();contexts=set();peer_rows={}
    def visit(path,kind,state,chain):
        if len(seen)>=128:report['gaps'].append('file_limit');return
        path=path.resolve()
        if not path.is_relative_to(directory):report['gaps'].append('include_outside_asterisk_directory');return
        if path in chain:report['gaps'].append('include_cycle');return
        key=(path,kind)
        if key in seen:report['gaps'].append('repeated_include_requires_review:'+path.name);return
        seen.add(key)
        try:
            info=path.stat()
            if info.st_size>524288:raise ValueError()
            lines=path.read_text(errors='replace').splitlines()
        except (OSError,ValueError):report['gaps'].append('missing_or_oversized_file:'+path.name);return
        relative=str(path.relative_to(directory))
        report['files'].append({'file':relative,'mode':oct(info.st_mode&0o777),'uid':info.st_uid,'gid':info.st_gid})
        for number,raw in enumerate(lines,1):
            text=raw.split(';',1)[0].strip()
            if not text:continue
            if text.startswith('#exec'):
                report['gaps'].append('dynamic_exec_not_executed:'+relative);continue
            include=re.fullmatch(r'#(tryinclude|include)\s+["<]?([^">]+)[">]?',text)
            if include:
                pattern=include[2].strip();pattern=str(directory/pattern) if not Path(pattern).is_absolute() else pattern
                targets=sorted(glob.glob(pattern))[:128]
                if not targets:report['gaps'].append('unresolved_include:'+relative+':'+str(number))
                for target in targets:
                    resolved=Path(target).resolve()
                    if resolved.is_relative_to(directory):
                        report['file_includes'].append({'file':relative,'line':number,'target':str(resolved.relative_to(directory))})
                    visit(Path(target),kind,state,chain|{path})
                continue
            section=re.match(r'^\[([A-Za-z0-9_.-]{1,96})\](.*)$',text)
            if section:
                state['context']=section[1];state['extension']=None
                if kind=='sip':
                    row={'section':section[1],'file':relative,'line':number,'template_or_inheritance':bool(section[2]),'settings':{}}
                    report['peers'].append(row);peer_rows[section[1]]=row
                else:contexts.add(section[1])
                continue
            context=state.get('context')
            if not context:continue
            if kind=='sip':
                item=re.match(r'([A-Za-z_]+)\s*(?:=>|=)\s*(.*)',text)
                if not item:continue
                name,value=item[1].lower(),item[2].strip()
                row=peer_rows.get(context)
                if row is None:continue
                if name in AUTH_FIELDS:row['settings'][name+'_configured']=bool(value)
                elif name in SIP_FIELDS:
                    if re.fullmatch(r'[A-Za-z0-9_.,/:&@!+ -]{1,180}',value):
                        row['settings'].setdefault(name,[]).append(value)
                    else:row['settings'][name]=['<nonliteral_or_omitted>']
                continue
            item=re.match(r'(exten|same|include|switch|eswitch)\s*=>\s*(.*)',text)
            if not item:continue
            directive,body=item.groups()
            if directive=='include':
                target=body.split(',',1)[0].strip()
                if SAFE_NAME.fullmatch(target):
                    report['context_includes'].append({'context':context,'target':target,'file':relative,'line':number,'conditional':',' in body})
                continue
            if directive in {'switch','eswitch'}:
                report['gaps'].append('dynamic_dialplan_switch:'+context);continue
            parts=body.split(',',2 if directive=='exten' else 1)
            if directive=='exten':
                if len(parts)!=3:continue
                extension,priority,app=parts;state['extension']=extension.strip()
            else:
                if len(parts)!=2:continue
                priority,app=parts
            pattern=state.get('extension')
            summary=action_summary(app)
            if pattern and (any(matches(pattern,ext) for ext in EXTENSIONS) or summary.get('extension_references')):
                if len(report['routes'])>=512:report['gaps'].append('route_limit');continue
                report['routes'].append({'file':relative,'line':number,'context':context,
                    'pattern':pattern.split('/',1)[0],'caller_id_condition': '/' in pattern,
                    'priority':priority.strip() if re.fullmatch(r'[0-9n]+(?:\([A-Za-z0-9_-]+\))?',priority.strip()) else '<label>',
                    'matches':[ext for ext in EXTENSIONS if matches(pattern,ext)],**summary})
    for name,kind in (('sip.conf','sip'),('extensions.conf','dialplan')):
        visit(directory/name,kind,{},set())
    report['extensions_bot_reachable_from_extensions_conf']=(directory/'extensions-bot.conf','dialplan') in seen
    if not report['extensions_bot_reachable_from_extensions_conf']:
        visit(directory/'extensions-bot.conf','dialplan',{},set())
    report['context_names']=sorted(contexts)
    return report


def gateway_environment_text(text):
    allowed={'GATEWAY_ENABLED','GATEWAY_PORT','GATEWAY_MAX_SESSIONS','GATEWAY_SESSION_SECONDS'}
    result={'values':{},'duplicates':[],'other_values_omitted':True}
    for line in text.splitlines():
        key,separator,value=line.strip().partition('=')
        if separator and key in allowed:
            if key in result['values']:result['duplicates'].append(key)
            value=value.strip().strip('"\'')
            valid=value in {'yes','no'} if key=='GATEWAY_ENABLED' else bool(re.fullmatch('[0-9]{1,6}',value))
            result['values'][key]=value if valid else '<invalid>'
    return result


def unit_fragments(text):
    """Ordered declarations, including resets; never inline environment/credentials."""
    result=[];section=None;fragment=None
    allowed={'User','Group','WorkingDirectory','EnvironmentFile','RuntimeDirectory','RuntimeDirectoryMode',
        'NoNewPrivileges','ProtectSystem','ProtectHome','UMask','SupplementaryGroups','Restart','RestartPreventExitStatus'}
    for line in text.splitlines():
        if line.startswith('# /'):fragment=line[2:];continue
        if line.startswith('['):section=line;continue
        key,sep,value=line.partition('=')
        if section!='[Service]' or not sep:continue
        if key in allowed and re.fullmatch(r'[A-Za-z0-9_./: -]*',value):
            result.append({'fragment':fragment,'directive':key,'value':value})
        elif key=='LoadCredential':
            valid=not value or bool(re.fullmatch(r'[A-Za-z0-9_-]+:/[A-Za-z0-9_./-]+',value))
            result.append({'fragment':fragment,'directive':key,'mapping':value if valid else '<nonliteral_omitted>'})
        elif key in {'ExecStart','ExecStartPre','Environment','SetCredential','SetCredentialEncrypted'}:
            result.append({'fragment':fragment,'directive':key,'reset':not bool(value),'value_omitted':True,
                'expected_gateway_entrypoint':key=='ExecStart' and '/opt/medicare-lab/voicebot/deploy/internal-gateway/run.py' in value})
    return result


def peer_runtime(text):
    result={}
    for key in ('Addr->IP','Defaddr->IP','Context','Prim.Transp.','Allowed.Trsp','Codecs','DirectMedia','Insecure'):
        match=re.search(r'^\s*'+re.escape(key)+r'\s*:\s*([^\r\n]+)',text,re.M)
        if match and re.fullmatch(r'[A-Za-z0-9_./:,() &+\[\]-]{1,180}',match[1].strip()):result[key]=match[1].strip()
    for key in ('Secret','Remote Secret','MD5Secret'):
        match=re.search(r'^\s*'+re.escape(key)+r'\s*:\s*([^\r\n]+)',text,re.M)
        if match:result[key+'_set']=match[1].strip()=='<Set>'
    return result


def cli_routes(text):
    rows=[];context=None;pattern=None
    for line in text.splitlines():
        heading=re.search(r"Context '([A-Za-z0-9_.-]+)'",line)
        if heading:context=heading[1]
        extension=re.match(r"\s*'([^']+)'\s*=>",line)
        if extension:pattern=extension[1].split('/',1)[0]
        action=re.search(r'\b([0-9]+)\.\s+([A-Za-z][A-Za-z0-9_]*\(.*\))\s*(?:\[[^\]]*\])?$',line)
        if action:
            source=re.search(r'\[([A-Za-z0-9_./-]+):([0-9]+)\]\s*$',line)
            row={'context':context,'pattern':pattern,'priority':int(action[1]),**action_summary(action[2])}
            if source:row['source_file'],row['source_line']=source[1],int(source[2])
            rows.append(row)
    return rows[:128]


def collect():
    report={'scope':'read_only_server_inspection','calls_initiated':False,'services_modified':False,
            'credentials_exported':False,'gaps':[]}
    deadline=time.monotonic()+120;count=0
    def run(argv):
        nonlocal count
        count+=1
        if count>80 or time.monotonic()>deadline:raise TimeoutError('audit_budget')
        result=subprocess.run(argv,capture_output=True,text=True,timeout=5)
        if result.returncode or len(result.stdout)>1048576:raise ValueError('command_unavailable_or_oversized')
        return result.stdout
    def inspect(label,fn):
        try:return fn()
        except Exception as exc:
            report['gaps'].append({'stage':label,'error_type':type(exc).__name__});return None
    report['configuration']=inspect('asterisk_configuration',lambda:configuration_snapshot('/etc/asterisk'))
    report['gateway_environment']=inspect('gateway_environment',lambda:gateway_environment_text(Path('/etc/medicare-telephone-gateway/gateway.env').read_text()))
    report['units']={}
    fields=('ActiveState','SubState','MainPID','NRestarts','User','Group','FragmentPath','DropInPaths',
            'WorkingDirectory','EnvironmentFiles','NeedDaemonReload','LoadCredential','ExecStart')
    for unit in UNITS:
        def unit_info():
            output=run(['systemctl','show',unit,*['--property='+field for field in fields]])
            values=dict(line.split('=',1) for line in output.splitlines() if '=' in line)
            # Only exact repository-entrypoint checks; never export argv or inline credentials.
            command=values.pop('ExecStart','')
            values['expected_gateway_entrypoint']='/opt/medicare-lab/voicebot/deploy/internal-gateway/run.py' in command
            values['credential_property_printable']=values.pop('LoadCredential','')!='[unprintable]'
            return values
        report['units'][unit]=inspect('unit_'+unit,unit_info)
    report['gateway_unit_fragments']=inspect('gateway_unit_fragments',lambda:unit_fragments(run(['systemctl','cat','--no-pager','medicare-telephone-gateway.service'])))
    gateway_unit=report['units'].get('medicare-telephone-gateway.service') or {}
    pid=gateway_unit.get('MainPID','0')
    if re.fullmatch('[1-9][0-9]*',pid):
        report['gateway_process_environment']=inspect('gateway_process_environment',lambda:gateway_environment_text(
            Path('/proc',pid,'environ').read_bytes().decode(errors='replace').replace('\x00','\n')))
    def credential_metadata():
        p=Path('/etc/medicare-telephone-gateway/credentials/deepgram');s=p.stat()
        return {'exists':True,'uid':s.st_uid,'gid':s.st_gid,'mode':oct(s.st_mode&0o777),'symlink':p.is_symlink(),'contents_read':False}
    report['credential_metadata']=inspect('credential_metadata',credential_metadata)
    def health():
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3);client.connect('/run/medicare-telephone-gateway/control.sock')
            client.sendall(b'{"op":"health"}\n');data=b''
            while b'\n' not in data and len(data)<8192:
                chunk=client.recv(8192-len(data))
                if not chunk:break
                data+=chunk
        value=json.loads(data)
        return {key:value[key] for key in ('service','ready','port','admissions','active_sessions','capacity',
            'accepted','completed','rejected','errors','call_control','provider_connectivity','stt','voice','rate') if key in value}
    report['gateway_health']=inspect('gateway_health',health)
    def listeners():
        rows=[]
        for line in run(['ss','-ltnpH']).splitlines():
            columns=line.split()
            if len(columns)<4:continue
            host,_,port=columns[3].rpartition(':')
            if port in {'8380','9021','9022','9023','9024','9025'}:
                rows.append({'host':host,'port':int(port),'pids':[int(x) for x in re.findall(r'pid=([0-9]+)',line)]})
        return rows
    report['listeners']=inspect('listeners',listeners)
    def asterisk(command):return run(['/usr/sbin/asterisk','-rx',command])
    def settings():
        text=asterisk('core show settings')
        return [line.strip() for line in text.splitlines() if re.match(r'\s*(Configuration (file|directory)|Module directory|Run/Sockets directory|User|Group)\s*:',line)]
    report['asterisk_settings']=inspect('asterisk_settings',settings)
    def version():
        text=asterisk('core show version');m=re.search(r'Asterisk\s+([0-9][A-Za-z0-9.+~_-]*)',text)
        return m[1] if m else 'unclassified'
    report['asterisk_version']=inspect('asterisk_version',version)
    report['modules']={}
    for module in ('chan_sip','app_audiosocket','res_audiosocket','chan_audiosocket','res_agi','app_exec'):
        report['modules'][module]=inspect('module_'+module,lambda module=module:bool(re.search(
            r'^'+module+r'\.so\s+.*\s[0-9]+\s+Running(?:\s+\S+)?\s*$',asterisk('module show like '+module+'.so'),re.M)))
    def peers():
        names=[]
        for line in asterisk('sip show peers').splitlines():
            fields=line.split()
            if len(fields)>2 and SAFE_NAME.fullmatch(fields[0].split('/')[0]) and re.match(r'(?:[0-9]+\.|\(Unspecified\))',fields[1]):
                names.append(fields[0].split('/')[0])
        if len(names)>16:report['gaps'].append('peer_query_limit')
        return {name:inspect('peer_'+name,lambda name=name:peer_runtime(asterisk('sip show peer '+name))) for name in names[:16]}
    report['effective_peers']=inspect('effective_peers',peers)
    config=report.get('configuration') or {}
    contexts={row['settings']['context'][-1] for row in config.get('peers',[]) if row['settings'].get('context')}
    contexts.update(row['Context'] for row in (report.get('effective_peers') or {}).values() if row and 'Context' in row)
    contexts.update(row['context'] for row in config.get('routes',[]) if '79791' in row['matches'])
    contexts.update(row['destination_context'] for row in config.get('routes',[]) if row.get('destination_context'))
    for row in config.get('routes',[]):contexts.update(row.get('destination_contexts',[]))
    report['effective_dialplans']=[]
    if len(contexts)>12:report['gaps'].append('context_query_limit')
    for context in sorted(contexts)[:12]:
        if not SAFE_NAME.fullmatch(context):continue
        for ext in EXTENSIONS:
            rows=inspect('dialplan_'+ext+'@'+context,lambda ext=ext,context=context:cli_routes(asterisk('dialplan show '+ext+'@'+context)))
            report['effective_dialplans'].append({'context':context,'extension':ext,'actions':rows})
    report['note']='Source definitions are not proof of loaded resolution. Dynamic/realtime includes and missing context evidence require administrator review.'
    return report


if __name__=='__main__':
    if sys.platform!='linux' or os.geteuid()!=0:raise SystemExit('Run read-only inspection as root on Ubuntu')
    print(json.dumps(collect(),indent=2))
