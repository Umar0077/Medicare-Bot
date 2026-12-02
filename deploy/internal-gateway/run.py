"""Restricted systemd composition root. Does not load the browser or project .env."""
import argparse
import asyncio
import logging
import os
from pathlib import Path
import signal
import socket
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def settings(env):
    port = int(env.get('GATEWAY_PORT', '9024'))
    sessions = int(env.get('GATEWAY_MAX_SESSIONS', '2'))
    duration = int(env.get('GATEWAY_SESSION_SECONDS', '180'))
    if port in (8380, 9021, 9022, 9023) or not 1024 <= port <= 65535:
        raise ValueError('Invalid or protected port')
    if not 1 <= sessions <= 4 or not 1 <= duration <= 600:
        raise ValueError('Invalid resource limits')
    return port, sessions, duration


def key_from_credentials(env):
    folder = env.get('CREDENTIALS_DIRECTORY')
    if not folder:
        raise ValueError('Missing systemd credentials directory')
    with (Path(folder)/'deepgram').open('rb') as stream:
        data = stream.read(8193)
    key = data.decode('utf-8').strip()
    if not key or len(data)>8192 or any(c in key for c in '\r\n\x00') or key.startswith(('REPLACE_', '<')):
        raise ValueError('Invalid Deepgram credential')
    return key


async def serve(key, port, sessions, duration):
    from telephony.internal_gateway import PersistentGateway, provider_services
    gateway = PersistentGateway(provider_services(key), port=port, max_sessions=sessions, session_seconds=duration)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopped.set)
    try:
        await gateway.start('/run/medicare-telephone-gateway/control.sock')
        notify('READY=1')
        print('Internal gateway ready; loopback only; native call control mocked', flush=True)
        while not stopped.is_set():
            notify('WATCHDOG=1')
            try:
                await asyncio.wait_for(stopped.wait(), 10)
            except TimeoutError:
                pass
    finally:
        try:
            notify('STOPPING=1')
        finally:
            await gateway.close()


def notify(message):
    address = os.environ.get('NOTIFY_SOCKET')
    if address:
        if address.startswith('@'):
            address = '\0'+address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.sendto(message.encode(), address)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    # Core INFO logs can contain utterances. The dedicated service records only
    # bounded aggregate diagnostics through the private health interface.
    logging.disable(logging.CRITICAL)
    try:
        if sys.platform != 'linux' or os.geteuid() == 0:
            raise ValueError('Dedicated non-root Linux account required')
        if sys.version_info[:2] != (3, 12):
            raise ValueError('Python 3.12 required')
        port, sessions, duration = settings(os.environ)
        key = key_from_credentials(os.environ)
        from telephony.preflight import validate_required_assets
        from voicebot.smart_mic import SileroVAD
        import numpy as np
        validate_required_assets()
        SileroVAD().probability(np.zeros(512, np.float32))
        if args.check:
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', port))
            print('Assets and credential format valid; proposed port available at check time; cloud not contacted')
            return 0
        if os.environ.get('GATEWAY_ENABLED') != 'yes':
            raise ValueError('GATEWAY_ENABLED must explicitly be yes')
        asyncio.run(serve(key, port, sessions, duration))
    except Exception as exc:
        print(f'Internal gateway startup/runtime failure: {type(exc).__name__}; inspect configuration, assets and port availability', file=sys.stderr)
        return 78 if isinstance(exc, (ValueError, OSError)) else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
