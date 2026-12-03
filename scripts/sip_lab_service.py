"""Separate isolated service; does not start/reconfigure Asterisk or existing gateways."""
import argparse
import asyncio
import logging
import os
from pathlib import Path
import signal
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telephony.sip_lab import SIPLab, observe_private_ami
from telephony.internal_gateway import provider_services
from telephony.preflight import validate_required_assets


def credential(name):
    path = Path(os.environ['CREDENTIALS_DIRECTORY'])/name
    data = path.read_text().strip()
    if not data or len(data)>8192 or any(c in data for c in '\r\n\x00'):
        raise ValueError('invalid_credential')
    return data


async def serve(args):
    if sys.platform!='linux' or os.geteuid()==0:
        raise ValueError('dedicated_nonroot_linux_required')
    if os.environ.get('LISA_ISOLATED_SIP_LAB')!='yes':
        raise ValueError('explicit_isolated_lab_authorization_required')
    validate_required_assets()
    lab = SIPLab(args.state, provider_services(credential('deepgram')), port=args.port,
                 return_enabled=args.allow_local_return)
    stopped = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stopped.set)
    observer = None
    try:
        await lab.start(args.control)
        observer = asyncio.create_task(observe_private_ami(lab, args.ami_port, credential('ami')))
        while not stopped.is_set():
            lab.expire()
            if observer.done():
                observer.result()  # Fail closed; never silently reconnect/reconcile.
            try:
                await asyncio.wait_for(stopped.wait(), 1)
            except TimeoutError:
                pass
    finally:
        if observer:
            observer.cancel()
            await asyncio.gather(observer, return_exceptions=True)
        await lab.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', default='/var/lib/lisa-sip-lab')
    parser.add_argument('--control', default='/run/lisa-sip-lab/control.sock')
    parser.add_argument('--port', type=int, default=9025)
    parser.add_argument('--ami-port', type=int, default=15038)
    parser.add_argument('--allow-local-return', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(serve(args))
    except Exception as exc:
        print('Isolated SIP lab stopped: '+type(exc).__name__, file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
