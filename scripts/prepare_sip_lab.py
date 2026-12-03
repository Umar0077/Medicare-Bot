"""Generate two new private loopback PBXs; never start, reload or copy production."""
import argparse
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.verify_native_asterisk import configuration
from telephony.asterisk_lab import CONFIRMED_MODULE_DIR, module_path

EXTRA = ('res_sorcery_config','res_pjproject','res_rtp_asterisk','codec_ulaw','codec_alaw','chan_sip','app_dial','app_exec','res_agi')


def module_configuration():
    from telephony.asterisk_lab import MODULES
    prerequisites = ('res_sorcery_config','res_pjproject')
    return ('[modules]\nautoload=no\n'+''.join(f'preload={m}.so\n' for m in prerequisites)+
            ''.join(f'load={m}.so\n' for m in (*MODULES,*EXTRA) if m not in prerequisites))


def generate(root, module_dir, python):
    valid = re.fullmatch(r'/[A-Za-z0-9_./-]+', str(root)) if sys.platform=='linux' else root.is_absolute()
    if not valid or '..' in root.parts or any(c in str(root) for c in '\n\r"'):
        raise ValueError('simple_absolute_private_path_required')
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    password = secrets.token_hex(24)
    (root/'ami.secret').write_text(password)
    (root/'sip.secret').write_text(secrets.token_hex(24))
    secret = (root/'sip.secret').read_text()
    for role, port, other in [('bot',15060,15061),('return',15061,15060)]:
        folder = root/role
        folder.mkdir(mode=0o700)
        (folder/'recordings').mkdir(mode=0o700)
        configuration(folder, SimpleNamespace(identity=SimpleNamespace(media_id=uuid4())), 9025, module_dir)
        (folder/'modules.conf').write_text(module_configuration())
        (folder/'pjproject.conf').write_text('[log_mappings]\ntype=log_mappings\n')
        (folder/'sorcery.conf').write_text('[res_pjproject]\nlog_mappings=config,pjproject.conf,criteria=type=log_mappings\n')
        (folder/'rtp.conf').write_text(f'[general]\nrtpstart={24000 if role=="bot" else 24100}\nrtpend={24099 if role=="bot" else 24199}\nstrictrtp=yes\n')
        (folder/'logger.conf').write_text('[logfiles]\nconsole => warning,error\n')
        (folder/'sip.conf').write_text('[general]\nbindaddr=127.0.0.1\nbindport='+str(port)+'\n'
            'transport=udp\nallowguest=no\nalwaysauthreject=yes\ncontext=lab-deny\ndirectmedia=no\n'
            'disallow=all\nallow=ulaw\nallow=alaw\n'+
            f'\n[{"LAB_RETURN" if role=="bot" else "LAB_BOT"}]\ntype=peer\nhost=127.0.0.1\nport={other}\n'
            f'secret={secret}\nremotesecret={secret}\ndefaultuser={"LAB_BOT" if role=="bot" else "LAB_RETURN"}\n'
            f'context={"lab-ingress" if role=="bot" else "lab-closer"}\n'
            'deny=0.0.0.0/0.0.0.0\npermit=127.0.0.1/255.255.255.255\ndirectmedia=no\ndisallow=all\nallow=ulaw\nallow=alaw\nqualify=no\n')
        (folder/'manager.conf').write_text('[general]\nenabled='+('yes' if role=='bot' else 'no')+'\n'
            'webenabled=no\nbindaddr=127.0.0.1\nport=15038\n'
            f'[lisa-observer]\nsecret={password}\ndeny=0.0.0.0/0.0.0.0\npermit=127.0.0.1/255.255.255.255\nread=call,system\nwrite=\n')
        if role=='bot':
            helper = folder/'data/lisa_agi.py'
            script = Path(__file__).resolve().with_name('sip_lab_agi.py')
            helper.write_text(f'#!{python}\nimport runpy\nrunpy.run_path({str(script)!r}, run_name="__main__")\n')
            helper.chmod(0o700)
            (folder/'extensions.conf').write_text(f'''[general]
static=yes
writeprotect=yes
[lab-deny]
exten => _X.,1,Hangup(21)
[lab-ingress]
exten => 79791,1,AGI(lisa_agi.py,claim)
 same => n,GotoIf($["${{LISA_OK}}" != "1"]?deny)
 same => n,Answer()
 same => n,MixMonitor({folder}/recordings/${{UNIQUEID}}-mix.wav,r({folder}/recordings/${{UNIQUEID}}-incoming.wav)t({folder}/recordings/${{UNIQUEID}}-outgoing.wav))
 same => n,TryExec(AudioSocket(${{LISA_MEDIA}},127.0.0.1:9025))
 same => n,AGI(lisa_agi.py,route)
 same => n,GotoIf($["${{LISA_RETURN}}" != "25003"]?deny)
 same => n,Dial(SIP/LAB_RETURN/25003,20)
 same => n(deny),Hangup()
''')
        else:
            with (folder/'sip.conf').open('a') as stream:
                for name, endpoint_port, context in [('LAB_PARTICIPANT',15062,'lab-call'),('LAB_CLOSER',15063,'lab-deny')]:
                    stream.write(f'\n[{name}]\ntype=peer\nhost=127.0.0.1\nport={endpoint_port}\nsecret={secret}\nremotesecret={secret}\ncontext={context}\ndeny=0.0.0.0/0.0.0.0\npermit=127.0.0.1/255.255.255.255\ndirectmedia=no\ndisallow=all\nallow=ulaw\nallow=alaw\nqualify=no\n')
            (folder/'extensions.conf').write_text('''[general]
static=yes
writeprotect=yes
[lab-deny]
exten => _X.,1,Hangup(21)
[lab-call]
exten => 79791,1,SIPAddHeader(X-Lisa-Ticket:${SIP_HEADER(X-Lisa-Ticket)})
 same => n,Dial(SIP/LAB_BOT/79791,20)
 same => n,Hangup()
[lab-closer]
exten => 25003,1,Dial(SIP/LAB_CLOSER,20)
 same => n,Hangup()
''')
    for file in root.rglob('*'):
        if file.is_file() and file.suffix!='.py':
            file.chmod(0o600)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True)
    p.add_argument('--module-dir', default=CONFIRMED_MODULE_DIR)
    args=p.parse_args()
    if sys.platform!='linux' or os.geteuid()==0:
        raise SystemExit('Dedicated non-root Linux account required')
    from telephony.asterisk_lab import validate_modules
    module_dir = module_path(args.module_dir)
    validate_modules(str(module_dir))
    from telephony.module_symbols import preflight_symbols
    preflight_symbols(module_dir)
    for name in EXTRA:
        file=Path(module_dir)/(name+'.so')
        module_path(str(file))
        if not file.is_file() or not os.access(file, os.R_OK):
            raise SystemExit('Missing/unreadable private module: '+name)
        result=subprocess.run(['ldd', str(file)], capture_output=True, text=True, timeout=5)
        if result.returncode or 'not found' in result.stdout+result.stderr:
            raise SystemExit('Unresolved private module dependency: '+name)
    for kind, ports in ((socket.SOCK_STREAM,(9025,15038)),
                        (socket.SOCK_DGRAM,(*range(15060,15064),*range(24000,24200)))):
        for port in ports:
            with socket.socket(socket.AF_INET,kind) as probe:
                probe.bind(('127.0.0.1',port))
    os.umask(0o077)
    generate(Path(args.output), module_dir, sys.executable)
    print('Generated private loopback SIP lab; no process started; no route installed')


if __name__=='__main__':
    main()
