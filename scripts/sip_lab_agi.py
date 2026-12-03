#!/usr/bin/env python3
"""Private local AGI admission/return permit. No shell or HTTP operations."""
import json
import os
import re
import socket
import sys


def rpc(request, path=None):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(4)
        client.connect(path or os.environ.get('LISA_SIP_CONTROL', '/run/lisa-sip-lab/control.sock'))
        client.sendall(json.dumps(request).encode()+b'\n')
        data = b''
        while not data.endswith(b'\n') and len(data)<524288:
            chunk = client.recv(min(65536,524288-len(data)))
            if not chunk:
                break
            data += chunk
    if not data.endswith(b'\n'):
        raise ValueError('control_reply_incomplete_or_oversized')
    reply = json.loads(data)
    if 'error' in reply:
        raise ValueError('admission_rejected')
    return reply


def command(text):
    print(text, flush=True)
    response = sys.stdin.readline(4096).strip()
    if not response.startswith('200 result='):
        raise ValueError('agi_command_failed')
    return response


def variable(name):
    response = command('GET VARIABLE '+name)
    match = re.fullmatch(r'200 result=1 \(([A-Za-z0-9-]{1,128})\)', response)
    if not match:
        raise ValueError('missing_agi_variable')
    return match[1]


def main():
    env = {}
    for _ in range(80):
        line = sys.stdin.readline(4096).strip()
        if not line:
            break
        key, value = line.split(': ', 1)
        env[key] = value
    # Always initialize deny before any credential or RPC operation.
    command('SET VARIABLE LISA_OK 0')
    command('SET VARIABLE LISA_RETURN DENY')
    uid = env['agi_uniqueid']
    operation = env.get('agi_arg_1')
    if operation=='claim':
        ticket = variable('SIP_HEADER(X-Lisa-Ticket)')
        if not re.fullmatch('[a-f0-9]{64}', ticket):
            raise ValueError('invalid_ticket')
        reply = rpc({'op':'claim', 'ticket':ticket, 'uniqueid':uid})
        if not re.fullmatch('[a-f0-9]{64}', reply['handle']) or not re.fullmatch('[a-f0-9-]{36}', reply['media_uuid']):
            raise ValueError('invalid_admission_reply')
        command('SET VARIABLE LISA_HANDLE '+reply['handle'])
        command('SET VARIABLE LISA_MEDIA '+reply['media_uuid'])
        command('SET VARIABLE LISA_OK 1')
    elif operation=='route':
        handle = variable('LISA_HANDLE')
        reply = rpc({'op':'route', 'handle':handle, 'uniqueid':uid})
        if reply.get('route')=='25003':
            command('SET VARIABLE LISA_RETURN 25003')
    else:
        raise ValueError('invalid_agi_operation')


if __name__=='__main__':
    try:
        main()
    except Exception:
        # No secrets, channel IDs, provider text or exception payloads on stderr.
        print('Isolated AGI denied', file=sys.stderr)
        raise SystemExit(1)
