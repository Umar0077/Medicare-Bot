"""Operator-only control client. UUID admission values are secrets, not log IDs."""
import argparse
import json
import socket


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('health', 'admit', 'revoke'))
    parser.add_argument('--synthetic-only', action='store_true')
    parser.add_argument('--mode', choices=('bot_first', 'user_first'), default='bot_first')
    parser.add_argument('--uuid')
    args = parser.parse_args()
    request = {'op': args.operation}
    if args.operation == 'admit':
        if not args.synthetic_only:
            parser.error('--synthetic-only is required')
        request.update(synthetic_only=True, mode=args.mode)
    elif args.operation == 'revoke':
        if not args.uuid:
            parser.error('--uuid is required')
        request['uuid'] = args.uuid
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect('/run/medicare-telephone-gateway/control.sock')
        client.sendall(json.dumps(request).encode()+b'\n')
        response = b''
        while not response.endswith(b'\n') and len(response) < 4096:
            chunk = client.recv(4096-len(response))
            if not chunk:
                break
            response += chunk
    data = json.loads(response)
    print(json.dumps(data, indent=2))
    return 1 if 'error' in data or (args.operation == 'health' and not data.get('ready')) else 0


if __name__ == '__main__':
    raise SystemExit(main())
