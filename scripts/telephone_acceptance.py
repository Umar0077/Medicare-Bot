"""Operator-run acceptance of the persistent gateway; never controls the host PBX.

Fixed synthetic utterances only. All Asterisk commands address a private -C file.
No credentials, UUIDs, transcripts or raw CLI output are included in reports.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import time
from types import SimpleNamespace
from uuid import UUID, uuid4
from datetime import datetime, timezone
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from telephony.audio import EncodedSpeech, PCMResampler, SpeechDecoder
from telephony.capacity import Capacity
from telephony.config import SimulationConfig
from telephony.models import CallIdentity
from telephony.native_lab import MockCloserEndpoint
from telephony.registry import CallRegistry
from scripts.verify_native_asterisk import configuration, command, audio_evidence
from telephony.asterisk_lab import (CONFIRMED_MODULE_DIR, MODULES, StartupError,
    validate_modules, validate_private_directories, diagnostic_summary)

CONTROL = '/run/medicare-telephone-gateway/control.sock'
PHRASES = {
    'greeting': 'Hello Lisa. This is a synthetic test. Can you tell me why you are calling?',
    'refusal': 'No thank you. I am not interested.',
    'optout': 'Please do not call me again. Remove me from your calling list.',
    'interruption': 'Stop. I withdraw my consent. Do not call me again.',
}


async def control(request):
    reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(CONTROL, limit=4096), 3)
    try:
        writer.write(json.dumps(request).encode() + b'\n')
        await asyncio.wait_for(writer.drain(), 3)
        response = json.loads(await asyncio.wait_for(reader.readline(), 3))
        if 'error' in response:
            raise RuntimeError('gateway_control_rejected')
        return response
    finally:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), 2)


def idle(health):
    return (health.get('ready') is True and health.get('active_sessions') == 0
            and health.get('admissions') == 0 and not any(health.get('capacity', {}).values()))


async def wait_until(predicate, seconds):
    async with asyncio.timeout(seconds):
        while not await predicate():
            await asyncio.sleep(.1)


async def synthesize(scenario):
    import edge_tts
    encoded = bytearray()
    # A different caller voice prevents confusing input with Lisa's Emma output.
    async with asyncio.timeout(30):
        async for chunk in edge_tts.Communicate(PHRASES[scenario], 'en-US-GuyNeural', rate='+0%').stream():
            if chunk['type'] == 'audio':
                encoded.extend(chunk['data'])
                if len(encoded) > 512000:
                    raise ValueError('synthetic_speech_size_bound')
    decoder, resampler = SpeechDecoder(), PCMResampler(16000, 8000)
    try:
        pcm = decoder.decode(EncodedSpeech(bytes(encoded), 'audio/mpeg', 'edge_tts', 'en-US-GuyNeural'))
        return b''.join(resampler.process(pcm[i:i+2048]) for i in range(0, len(pcm), 2048))
    finally:
        await decoder.close()
        await resampler.close()


def private_config(root, ticket, port, module_dir=CONFIRMED_MODULE_DIR):
    """Reuse the verified native lab config; replace only synthetic caller routing."""
    uid = UUID(ticket)
    if uid.version != 4 or not 1024 <= port <= 65535 or port in (8380, 9021, 9022, 9023):
        raise ValueError('invalid_admission_or_port')
    # Paths are interpolated into dialplan/CLI. Never accept shell/dialplan syntax.
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(root)):
        raise ValueError('unsafe_private_path')
    configuration(root, SimpleNamespace(identity=SimpleNamespace(media_id=uid)), port, module_dir)
    path = root / 'extensions.conf'
    text = path.read_text().replace(f't({root}/outgoing.wav)', f't({root}/outgoing.sln)')
    text += f'''\n[lab-caller]
exten => say,1,Playback({root}/speech)
 same => n,Wait(20)
 same => n,Hangup()
'''
    path.write_text(text)


class OutputObserver:
    """Observe actual PCM energy, not file existence or a fake playout ACK."""
    def __init__(self):
        self.offset = 0
        self.first = self.last = None

    def update(self, path, now):
        if not path.exists():
            return
        with path.open('rb') as stream:
            stream.seek(self.offset)
            data = stream.read(32000)
        data = data[:len(data)//2*2]
        self.offset += len(data)
        if data and np.max(np.abs(np.frombuffer(data, '<i2').astype(np.int32))) > 100:
            self.first = now if self.first is None else self.first
            self.last = now

    def ready(self, now, interrupt):
        if self.first is None:
            return False
        return (now-self.first >= .3 and now-self.last < .4) if interrupt else now-self.last >= 1.2


def pcm_evidence(path):
    data = path.read_bytes()
    if len(data) % 2 or len(data) > 8000*2*100:
        raise ValueError('recording_bound_or_format')
    samples = np.frombuffer(data, '<i2').astype(float)
    rms = float(np.sqrt(np.mean(samples*samples))) if len(samples) else 0
    if rms < 30:
        raise AssertionError('no_audible_gateway_output')
    return {'samples': len(samples), 'rate': 8000, 'rms': round(rms, 2)}


def incoming_evidence(path):
    with wave.open(str(path)) as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (8000, 1, 2):
            raise ValueError('incoming_format')
        data = stream.readframes(stream.getnframes())
    samples = np.frombuffer(data, '<i2').astype(float)
    rms = float(np.sqrt(np.mean(samples*samples))) if len(samples) else 0
    if rms < 30:
        raise AssertionError('synthetic_caller_not_received')
    return {'samples': len(samples), 'rms': round(rms, 2)}


async def mocked_contracts():
    registry = CallRegistry(Capacity(SimulationConfig()))
    identity = CallIdentity()
    owner = registry.expect(identity)
    fields = dict(function='ra_call_control', stage='EXTENSIONTRANSFER', agent_user=identity.agent,
                  value=identity.native_call, phone_number='25003', status='RAXFER')
    checks = 0
    try:
        for outcome in ('accepted', 'rejected', 'unknown'):
            endpoint = MockCloserEndpoint(identity, registry, outcome)
            result = await endpoint.invoke(fields)
            if result['result'] != outcome or result['answered'] or result['caller_connected']:
                raise AssertionError('mock_completion_contract')
            checks += 1
            try:
                await endpoint.invoke(fields)
            except ValueError:
                checks += 1
            else:
                raise AssertionError('duplicate_not_rejected')
        for change in ({'val': 'RAXFER'}, {'phone_number': '25002'}, {'agent_user': 'SIM_WRONG'}, {'value': 'SIM_STALE'}):
            try:
                await MockCloserEndpoint(identity, registry).invoke({**fields, **change})
            except ValueError:
                checks += 1
            else:
                raise AssertionError('invalid_contract_accepted')
    finally:
        registry.release(identity.internal_id, owner)
    if registry.entries or any(registry.capacity.snapshot().values()):
        raise AssertionError('mock_registry_leak')
    return {'status': 'PASS_MOCK_ONLY', 'checks': checks, 'destination': '25003',
            'deployed_build_verified': False, 'native_transfer_verified': False}


async def run_native(root, scenario, report, module_dir=CONFIRMED_MODULE_DIR, startup_only=False):
    ticket = None
    process = None
    before = None
    originated = False
    session_passed = False
    config = root / 'asterisk.conf'
    try:
        report['stage'] = 'module_preflight'
        report['module_preflight'] = await asyncio.to_thread(validate_modules, module_dir)
        # This UUID is NOT an admission. No channel is originated during startup.
        placeholder = str(uuid4())
        report['stage'] = 'private_directory_validation'
        private_config(root, placeholder, 9024, module_dir)
        validate_private_directories(root)
        report['stage'] = 'private_asterisk_start'
        with (root / 'private-console.log').open('wb') as log:
            process = await asyncio.create_subprocess_exec('/usr/sbin/asterisk', '-f', '-n', '-C', str(config), stdout=log, stderr=log,
                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': str(root/'data')})
        async def ready():
            if process.returncode is not None:
                raise StartupError('private_asterisk_exited', child_exit_code=process.returncode)
            if not (root / 'run/asterisk.ctl').exists():
                return False
            try:
                version = await command(config, 'core show version')
            except (RuntimeError, TimeoutError):
                return False  # Socket existence alone is not CLI readiness.
            version_match = re.search(r'\bAsterisk (18\.10\.0(?:[~+_-][A-Za-z0-9.+~_-]+)?)(?:\s|$)', version)
            if not version_match:
                raise StartupError('private_asterisk_version_mismatch')
            report['asterisk_version'] = version_match.group(1)
            return True
        await wait_until(ready, 15)
        report['stage'] = 'private_configuration_validation'
        settings = await command(config, 'core show settings')
        if report['module_preflight']['module_directory'] not in settings or str(root/'run') not in settings:
            raise StartupError('private_runtime_directories_mismatch')
        missing = []
        for module in MODULES:
            output = await command(config, f'module show like {module}.so')
            if not re.search(r'^'+re.escape(module)+r'\.so\s+.*\bRunning\b', output, re.M):
                missing.append(module+'.so')
        if missing:
            raise StartupError('private_modules_not_running', missing_modules=missing)
        if 'AudioSocket(' not in await command(config, 'dialplan show 79791@lab-ingress'):
            raise StartupError('private_dialplan_not_loaded')
        if 'Playback(' not in await command(config, 'dialplan show 25003@lab-closer'):
            raise StartupError('private_closer_dialplan_not_loaded')
        report['startup'] = 'PASS'
        if startup_only:
            return
        report['stage'] = 'gateway_idle_check'
        before = await control({'op': 'health'})
        if not idle(before) or before.get('port') != 9024 or before.get('call_control') != 'mocked':
            raise StartupError('gateway_must_be_idle_on_9024_with_mocked_control')
        if (before.get('stt'), before.get('voice'), before.get('rate')) != ('nova-3', 'en-US-EmmaNeural', '+20%'):
            raise StartupError('unexpected_gateway_provider_settings')
        report['stage'] = 'synthetic_caller_synthesis'
        speech = await synthesize(scenario)
        (root / 'speech.sln').write_bytes(speech)
        report['stage'] = 'admission'
        ticket = (await control({'op': 'admit', 'synthetic_only': True,
                                'mode': 'user_first' if scenario == 'greeting' else 'bot_first'}))['uuid']
        if UUID(ticket).version != 4:
            raise StartupError('invalid_gateway_admission')
        path = root/'extensions.conf'
        path.write_text(path.read_text().replace(placeholder, ticket))
        # Reload ONLY the private process's dialplan, never the production PBX.
        await command(config, 'dialplan reload')
        if ticket not in await command(config, 'dialplan show 79791@lab-ingress'):
            raise StartupError('private_admission_route_not_loaded')
        originated = True
        await command(config, 'channel originate Local/79791@lab-ingress/n application Wait 65')
        report['stage'] = 'speech_trigger'
        observer = OutputObserver()
        async def can_speak():
            observer.update(root / 'outgoing.sln', time.monotonic())
            if scenario == 'greeting':
                health = await control({'op': 'health'})
                return health['accepted'] == before['accepted']+1
            return observer.ready(time.monotonic(), scenario == 'interruption')
        await wait_until(can_speak, 30)
        if scenario == 'greeting':
            await asyncio.sleep(2)  # User-First has no provider-ready event on the public control API.
        channels = await command(config, 'core show channels concise')
        names = [line.split('!')[0] for line in channels.splitlines()
                 if line.startswith('Local/79791@lab-ingress-') and line.split('!')[0].endswith(';1')]
        if len(names) != 1 or not re.fullmatch(r'Local/79791@lab-ingress-[0-9a-fA-F]+;1', names[0]):
            raise RuntimeError('private_caller_channel_not_unique')
        await command(config, f'channel redirect {names[0]} lab-caller,say,1')
        report['stage'] = 'caller_speech_and_response'
        async def finished():
            return '0 active channels' in await command(config, 'core show channels count')
        await wait_until(finished, 35)
        report['stage'] = 'directional_media_validation'
        report['media'] = {'incoming': incoming_evidence(root/'incoming.wav'),
                           'outgoing': pcm_evidence(root/'outgoing.sln'),
                           'interruption_sent_during_observed_output': scenario == 'interruption'}
        # This is a separate synthetic endpoint check, never a transfer of the caller.
        report['stage'] = 'isolated_25003_endpoint'
        await command(config, 'channel originate Local/25003@lab-closer/n application Wait 2')
        async def closer_finished():
            return (root/'closer.wav').exists() and await finished()
        await wait_until(closer_finished, 8)
        report['closer_endpoint'] = audio_evidence(root/'closer.wav', 880)
        report['native_transfer_verified'] = False
        session_passed = True
    except BaseException as exc:
        report['failed_stage'] = report['stage']
        report['startup_error'] = exc.details if isinstance(exc, StartupError) else {
            'reason': type(exc).__name__, 'errno': getattr(exc, 'errno', None)}
        raise
    finally:
        # Independent cleanup: a private PBX failure cannot skip ticket revocation.
        failures = []
        try:
            if process and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    process.kill()
                    await asyncio.wait_for(process.wait(), 5)
        except Exception:
            failures.append('private_asterisk_cleanup_failed')
        report['child_exit_code'] = process.returncode if process else None
        report['startup_log_summary'] = diagnostic_summary(root/'private-console.log')
        if ticket:
            try:
                await control({'op': 'revoke', 'uuid': ticket})
            except Exception:
                failures.append('ticket_revocation_failed')
        try:
            async def cleaned():
                return idle(await control({'op': 'health'}))
            if ticket:
                await wait_until(cleaned, 12)
                after = await control({'op': 'health'})
                delta = after['accepted']-before['accepted']
                report['gateway_accepted_delta'] = delta
                report['gateway_errors_delta'] = after['errors']-before['errors']
                allowed = {1} if session_passed else ({0, 1} if originated else {0})
                if report['gateway_errors_delta'] != 0 or delta not in allowed:
                    failures.append('gateway_session_count_or_error')
        except Exception:
            failures.append('gateway_cleanup_unverified')
        if failures:
            report['cleanup'] = 'FAIL'
            report['cleanup_errors'] = failures
            if 'failed_stage' not in report:
                report['failed_stage'] = 'cleanup'
                report['startup_error'] = {'reason': 'acceptance_cleanup_or_session_failed'}
                raise StartupError('acceptance_cleanup_or_session_failed')
        else:
            report['cleanup'] = 'PASS'


async def execute(args):
    report = {'baseline': 'b80eaa1', 'production_enabled': False, 'scenario': args.scenario,
              'status': 'FAIL', 'real_provider_acceptance': 'NOT_RUN'}
    report['contracts'] = await mocked_contracts()
    if args.contracts_only:
        report['status'] = 'PASS_MOCK_ONLY'
        print(json.dumps(report, indent=2))
        return 0
    if sys.platform != 'linux' or os.geteuid() == 0 or (not args.startup_only and not args.authorized_synthetic):
        raise ValueError('nonroot_linux_and_explicit_synthetic_authorization_required')
    output = Path(args.output or ('telephone-acceptance-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))).resolve()
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    os.chmod(output, 0o700)
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    try:
        with tempfile.TemporaryDirectory(prefix='lisa-accept-', dir='/tmp') as folder:
            root = Path(folder)
            try:
                if not args.startup_only:
                    report['real_provider_acceptance'] = 'REQUESTED_NOT_VERIFIED'
                await run_native(root, args.scenario, report, args.module_dir, args.startup_only)
                report['status'] = 'PASS_STARTUP_ONLY' if args.startup_only else 'PENDING_AUDIO_REVIEW'
                if not args.startup_only:
                    report['real_provider_acceptance'] = 'MEDIA_CHECKS_PASS_SEMANTICS_UNVERIFIED'
            finally:
                # Copy only bounded synthetic audio, never UUID-bearing dialplan/logs.
                for name in ('incoming.wav', 'outgoing.sln', 'closer.wav'):
                    source = root/name
                    if source.exists() and source.stat().st_size <= 16000*100+100:
                        if name == 'outgoing.sln':
                            with wave.open(str(output/'outgoing.wav'), 'wb') as recording:
                                recording.setnchannels(1)
                                recording.setsampwidth(2)
                                recording.setframerate(8000)
                                recording.writeframes(source.read_bytes())
                        else:
                            (output/name).write_bytes(source.read_bytes())
    except (Exception, asyncio.CancelledError) as exc:
        report['status'] = 'FAIL'
        report['error_type'] = type(exc).__name__
    finally:
        (output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps(report, indent=2))
    return {'PENDING_AUDIO_REVIEW': 2, 'PASS_STARTUP_ONLY': 0}.get(report['status'], 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--contracts-only', action='store_true')
    parser.add_argument('--authorized-synthetic', action='store_true')
    mode.add_argument('--startup-only', action='store_true', help='Private PBX readiness/cleanup only; no tickets, media or cloud')
    parser.add_argument('--module-dir', default=CONFIRMED_MODULE_DIR, help='Administrator-verified installed module directory')
    parser.add_argument('--scenario', choices=PHRASES, default='optout')
    parser.add_argument('--output', help='New result directory; default includes UTC timestamp')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        return asyncio.run(execute(args))
    except Exception as exc:
        print(json.dumps({'status': 'FAIL', 'error_type': type(exc).__name__}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
