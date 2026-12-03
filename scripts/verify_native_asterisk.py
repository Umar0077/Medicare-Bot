"""Native Asterisk probe: requires a disposable --network none Linux container.

Starts only a private Asterisk process, Local channels and synthetic recordings.
Never uses the host PBX control socket, SIP, RTP, AMI or VICIdial credentials.
"""
import asyncio
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import wave
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telephony.native_lab import InternalTestGateway
from telephony.asterisk_lab import MODULES, CONFIRMED_MODULE_DIR, module_path, StartupError


def isolation_guard():
    if sys.platform != 'linux' or not Path('/.dockerenv').exists():
        raise RuntimeError('disposable_linux_container_required')
    if os.environ.get('MEDICARE_NATIVE_LAB') != '1':
        raise RuntimeError('explicit_lab_environment_required')
    if {name for _, name in socket.if_nameindex()} != {'lo'}:
        raise RuntimeError('network_none_required')
    if os.geteuid() == 0:
        raise RuntimeError('nonroot_lab_user_required')


def tone(path, frequency, seconds=8):
    samples = np.rint(2500*np.sin(2*np.pi*frequency*np.arange(8000*seconds)/8000)).astype('<i2')
    path.write_bytes(samples.tobytes())


def audio_evidence(path, frequency):
    with wave.open(str(path)) as stream:
        rate = stream.getframerate()
        if rate != 8000 or stream.getsampwidth() != 2 or stream.getnchannels() != 1:
            raise AssertionError('native_recording_format')
        samples = np.frombuffer(stream.readframes(stream.getnframes()), '<i2').astype(float)
    if not len(samples):
        raise AssertionError('empty_native_recording')
    spectrum = np.abs(np.fft.rfft(samples))**2
    frequencies = np.fft.rfftfreq(len(samples), 1/rate)
    energy = float(spectrum[np.abs(frequencies-frequency) < 5].sum()/max(1, spectrum.sum()))
    rms = float(np.sqrt(np.mean(samples*samples)))
    if rms < 30 or energy < .2:
        raise AssertionError(f'native_audio_missing_{frequency}Hz: rms={rms}, fraction={energy}')
    return dict(samples=len(samples), rate=rate, rms=round(rms, 2), tone_hz=frequency,
                pcm_energy=float((samples*samples).sum()), energy_fraction=round(energy, 4))


def configuration(root, gateway, port, module_dir=CONFIRMED_MODULE_DIR):
    module_dir = module_path(module_dir)
    for name in ('run', 'log', 'spool', 'data', 'db', 'keys'):
        (root/name).mkdir(exist_ok=True)
    (root/'asterisk.conf').write_text(f'''[directories]
astetcdir => {root}
astmoddir => {module_dir}
astvarlibdir => {root}/data
astdbdir => {root}/db
astkeydir => {root}/keys
astdatadir => /var/lib/asterisk
astagidir => {root}/data
astspooldir => {root}/spool
astrundir => {root}/run
astlogdir => {root}/log
[options]
verbose = 3
debug = 0
nofork = yes
''')
    modules = MODULES
    (root/'modules.conf').write_text('[modules]\nautoload=no\n'+''.join(f'load={m}.so\n' for m in modules))
    (root/'logger.conf').write_text('[logfiles]\nconsole => warning,error,notice,verbose\n')
    (root/'manager.conf').write_text('[general]\nenabled=no\nwebenabled=no\n')
    (root/'http.conf').write_text('[general]\nenabled=no\n')
    # Minimal private core configuration; never copy the production PBX files.
    for filename in ('acl.conf', 'features.conf', 'udptl.conf'):
        (root/filename).write_text('[general]\n')
    for filename in ('cdr.conf', 'cel.conf'):
        (root/filename).write_text('[general]\nenable=no\n')
    (root/'indications.conf').write_text('[general]\ncountry=us\n[us]\ndescription=United States\ndial=350+440\nbusy=480+620/500,0/500\nring=440+480/2000,0/4000\n')
    (root/'extensions.conf').write_text(f'''[general]
static=yes
writeprotect=yes
[lab-ingress]
exten => 79791,1,Answer()
 same => n,MixMonitor({root}/mix.wav,r({root}/incoming.wav)t({root}/outgoing.wav))
 same => n,AudioSocket({gateway.identity.media_id},127.0.0.1:{port})
 same => n,StopMixMonitor()
 same => n,Hangup()
[lab-closer]
exten => 25003,1,Answer()
 same => n,MixMonitor({root}/closer.wav)
 same => n,Playback({root}/closer-tone)
 same => n,StopMixMonitor()
 same => n,Hangup()
''')
    tone(root/'input.sln', 660)
    tone(root/'closer-tone.sln', 880, 1)


async def command(config, instruction):
    process = await asyncio.create_subprocess_exec('/usr/sbin/asterisk', '-C', str(config), '-rx', instruction,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), 5)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await asyncio.wait_for(process.wait(), 5)
        raise
    if process.returncode:
        raise StartupError('private_cli_failed', cli_exit_code=process.returncode)
    return output.decode(errors='replace')


async def probe(scenario):
    gateway = InternalTestGateway(scenario)
    process = None
    with tempfile.TemporaryDirectory(prefix='medicare-native-') as directory:
        root = Path(directory)
        port = await gateway.start()
        configuration(root, gateway, port, os.environ.get('MEDICARE_LAB_MODULE_DIR', CONFIRMED_MODULE_DIR))
        config = root/'asterisk.conf'
        with (root/'console.log').open('wb') as log:
            try:
                process = await asyncio.create_subprocess_exec('/usr/sbin/asterisk', '-f', '-n', '-C', str(config), stdout=log, stderr=log)
                async with asyncio.timeout(8):
                    while not (root/'run/asterisk.ctl').exists():
                        if process.returncode is not None:
                            raise RuntimeError('private_asterisk_start_failed')
                        await asyncio.sleep(.05)
                async with asyncio.timeout(8):
                    while True:
                        version = await command(config, 'core show version')
                        if '18.10.0' in version:
                            break
                        if process.returncode is not None:
                            raise RuntimeError('private_asterisk_exited')
                        await asyncio.sleep(.05)
                modules = await command(config, 'module show like audiosocket')
                if 'app_audiosocket.so' not in modules or 'res_audiosocket.so' not in modules:
                    raise AssertionError('audiosocket_not_loaded')
                ingress = await command(config, 'dialplan show 79791@lab-ingress')
                closer = await command(config, 'dialplan show 25003@lab-closer')
                if 'AudioSocket(' not in ingress or 'Playback(' not in closer:
                    raise AssertionError('lab_route_missing')
                await command(config, f'channel originate Local/79791@lab-ingress/n application Playback {root}/input')
                result = await asyncio.wait_for(asyncio.shield(gateway.result), 30)
                expected = {'optout': (2, 'DO_NOT_CALL', 'not_requested'),
                            'refusal': (3, 'NOT_INTERESTED', 'not_requested'),
                            'handoff': (6, 'TRANSFER_READY', 'pending')}[scenario]
                if (result['completions'], result['outcome'], result['handoff']) != expected:
                    raise AssertionError('native_terminal_outcome_or_completion_mismatch')
                # The closer is a separate local endpoint probe, NOT a VICIdial transfer.
                await command(config, 'channel originate Local/25003@lab-closer/n application Wait 2')
                async with asyncio.timeout(8):
                    while True:
                        channels = await command(config, 'core show channels count')
                        if '0 active channels' in channels:
                            break
                        await asyncio.sleep(.05)
                await command(config, 'core stop gracefully')
                await asyncio.wait_for(process.wait(), 5)
                result.update(asterisk=version.strip(), gateway_port=port, ingress='79791@lab-ingress', closer='25003@lab-closer',
                    incoming_audio=audio_evidence(root/'incoming.wav', 660),
                    outgoing_audio=audio_evidence(root/'outgoing.wav', 440),
                    closer_audio=audio_evidence(root/'closer.wav', 880),
                    active_channels_after=0, native_vicidial_transfer_verified=False)
                if any(result['capacity'].values()) or any(v != 'completed' for v in result['cleanup'].values()):
                    raise AssertionError('native_resource_leak')
                ratio = result['outgoing_audio']['pcm_energy']/max(1, result['tx_energy'])
                if not .98 <= ratio <= 1.02:
                    raise AssertionError(f'native_output_energy_not_preserved: {ratio}')
                result['outgoing_energy_ratio'] = ratio
                return result
            except BaseException:
                print((root/'console.log').read_text(errors='replace')[-12000:], file=sys.stderr)
                raise
            finally:
                await gateway.close()
                if process and process.returncode is None:
                    process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), 5)
                    except TimeoutError:
                        process.kill()
                        await process.wait()


async def main():
    isolation_guard()
    return {'isolated_native_asterisk': True, 'external_network': False, 'production_enabled': False,
            'results': [await probe(scenario) for scenario in ('optout', 'refusal', 'handoff')]}


if __name__ == '__main__':
    print(json.dumps(asyncio.run(main()), indent=2))
