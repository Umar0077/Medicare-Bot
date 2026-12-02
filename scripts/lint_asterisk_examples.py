"""Strict offline safety/structure checks for our inactive examples, not Asterisk validation."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def sections(text):
    result = {}; current = None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if not line.startswith(';'):
            raise ValueError(f'active directive at line {number}')
        if not line.startswith(';@ '):
            continue
        value = line[3:]
        if re.fullmatch(r'\[[A-Za-z0-9_-]+\]', value):
            current = value[1:-1]
            if current in result:
                raise ValueError('duplicate section')
            result[current] = []
        else:
            if current is None or not re.fullmatch(r'[a-z]+\s*=.*', value):
                raise ValueError('invalid example grammar')
            key, val = value.split('=', 1)
            result[current].append((key.strip(), val.strip()))
    return result


def validate(directory=ROOT / 'deploy/asterisk'):
    def read(name):
        return sections((directory / f'{name}.lab.conf.example').read_text())
    def require(actual, expected):
        if actual != expected:
            raise ValueError('example differs from reviewed isolated policy')
    sip = read('sip')
    require(set(sip), {'general', 'LAB_DIALER_A', 'LAB_DIALER_B', 'LAB_DIALER_C'})
    require(sip['general'], [('bindaddr','127.0.0.1'),('bindport','<LAB_SIP_PORT>'),
        ('allowguest','no'),('alwaysauthreject','yes'),('directmedia','no'),
        ('directrtpsetup','no'),('context','lab-deny'),('disallow','all'),('allow','ulaw'),('allow','alaw')])
    hosts = set()
    for letter, last in zip('ABC', (11,12,13)):
        host = f'192.0.2.{last}'
        values = sip[f'LAB_DIALER_{letter}']
        found = dict(values).get('host')
        if found in hosts:
            raise ValueError('duplicate peer host')
        hosts.add(found)
        require(values, [('type','peer'),('host',host),('port',f'<LAB_PEER_{letter}_PORT>'),
            ('context','from-vicidial-bot'),('secret',f'<LAB_{letter}_INBOUND_SECRET>'),
            ('remotesecret',f'<LAB_{letter}_OUTBOUND_SECRET>'),('defaultuser',f'<LAB_{letter}_AUTH_USER>'),
            ('deny','0.0.0.0/0.0.0.0'),('permit',host+'/255.255.255.255'),
            ('disallow','all'),('allow','ulaw'),('allow','alaw'),('directmedia','no'),
            ('directrtpsetup','no'),('qualify','no'),('dtmfmode','rfc2833')])
    require(read('extensions'), {
        'lab-deny':[('exten','> s,1,Hangup(21)'),('exten','> _X.,1,Hangup(21)')],
        'from-vicidial-bot':[('exten','> <LAB_BOT_EXTENSION>,1,NoOp(LAB ONLY - media disabled)'),('same','> n,Hangup(21)')],
        'bot-qualified-transfer':[('exten','> <LAB_CLOSER_EXTENSION>,1,NoOp(LAB ONLY - native control unimplemented)'),('same','> n,Hangup(21)')]})
    require(read('manager'), {'general':[('enabled','no'),('webenabled','no'),('bindaddr','127.0.0.1'),
        ('port','<LAB_AMI_PORT>'),('timestampevents','yes')], 'LAB_OBSERVER':[
        ('secret','<LAB_AMI_SECRET_FROM_STORE>'),('deny','0.0.0.0/0.0.0.0'),
        ('permit','127.0.0.1/255.255.255.255'),('read','call,dialplan'),('write','')]})
    require(read('rtp'), {'general':[('rtpstart','<LAB_RTP_START>'),('rtpend','<LAB_RTP_END>'),
        ('strictrtp','yes'),('srtpreplayprotection','yes')]})
    require(read('modules'), {'modules':[('autoload','no')]+[('load',x+'.so') for x in
        ('chan_sip','res_rtp_asterisk','codec_ulaw','codec_alaw','res_audiosocket','app_audiosocket')]})
    return 'PASS: five inactive templates; native Asterisk parsing remains pending'


if __name__ == '__main__':
    print(validate())
