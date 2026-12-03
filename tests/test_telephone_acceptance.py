import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from contextlib import contextmanager, ExitStack
from uuid import uuid4
import numpy as np

from scripts import telephone_acceptance as acceptance
from telephony import asterisk_lab as lab
from scripts import verify_native_asterisk as native


@contextmanager
def private_ready(root, version='18.10.0', transient_versions=()):
    process = Mock(returncode=None)
    process.wait = AsyncMock(return_value=0)
    process.terminate.side_effect = lambda: setattr(process, 'returncode', 0)
    def config(root, placeholder, port, module_dir):
        (root/'run').mkdir()
        (root/'run/asterisk.ctl').touch()
        (root/'extensions.conf').write_text('AudioSocket('+placeholder+') Playback(')
    pending_versions = iter(transient_versions)
    async def cli(config, instruction):
        if instruction == 'core show version':
            return next(pending_versions, 'Asterisk '+version+' built for fixture')
        if instruction == 'core show settings':
            return lab.CONFIRMED_MODULE_DIR+' '+str(root/'run')
        if instruction.startswith('module show like '):
            return instruction.split()[-1]+' fixture 0 Running'
        return (root/'extensions.conf').read_text()
    with ExitStack() as stack:
        stack.enter_context(patch.object(acceptance, 'validate_modules', return_value={'module_directory': lab.CONFIRMED_MODULE_DIR}))
        stack.enter_context(patch.object(acceptance, 'validate_private_directories'))
        stack.enter_context(patch.object(acceptance, 'private_config', side_effect=config))
        stack.enter_context(patch.object(acceptance, 'command', side_effect=cli))
        stack.enter_context(patch.object(acceptance.asyncio, 'create_subprocess_exec', new_callable=AsyncMock, return_value=process))
        yield process


class AcceptanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_mocked_closer_never_claims_deployed_transfer(self):
        report = await acceptance.mocked_contracts()
        self.assertEqual(report['checks'], 10)
        self.assertFalse(report['native_transfer_verified'])
        self.assertFalse(report['deployed_build_verified'])

    async def test_observer_requires_real_energy_and_quiet_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'output.sln'
            observer = acceptance.OutputObserver()
            path.write_bytes(bytes(320))
            observer.update(path, 1)
            self.assertFalse(observer.ready(10, False))
            with path.open('ab') as stream:
                stream.write(np.full(160, 1000, dtype='<i2').tobytes())
            observer.update(path, 2)
            self.assertTrue(observer.ready(2.31, True))
            self.assertFalse(observer.ready(2.31, False))
            self.assertTrue(observer.ready(3.3, False))
            self.assertFalse(observer.ready(3.3, True))

    async def test_protected_ports_and_dialplan_paths_rejected(self):
        for port in (8380, 9021, 9022, 9023):
            with self.assertRaises(ValueError):
                acceptance.private_config(Path('/tmp/private'), str(uuid4()), port)
        with self.assertRaises(ValueError):
            acceptance.private_config(Path('/tmp/unsafe,path'), str(uuid4()), 9024)

    async def test_silence_cannot_pass_audio_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'output.sln'
            path.write_bytes(bytes(3200))
            with self.assertRaises(AssertionError):
                acceptance.pcm_evidence(path)

    async def test_generated_config_is_private_and_has_no_production_includes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ticket = str(uuid4())
            # Windows temp paths differ; only bypass the Linux path grammar here.
            with patch.object(acceptance.re, 'fullmatch', return_value=True):
                acceptance.private_config(root, ticket, 9024)
            dialplan = (root/'extensions.conf').read_text()
            self.assertIn(f'AudioSocket({ticket},127.0.0.1:9024)', dialplan)
            self.assertIn('exten => 79791,1,Answer()', dialplan)
            self.assertIn('exten => 25003,1,Answer()', dialplan)
            self.assertNotIn('include', dialplan.lower())
            self.assertNotIn('Dial(', dialplan)
            modules = (root/'modules.conf').read_text()
            self.assertIn('autoload=no', modules)
            self.assertNotIn('chan_sip', modules)
            self.assertNotIn('chan_pjsip', modules)
            self.assertIn(f'astrundir => {root}/run', (root/'asterisk.conf').read_text())
            self.assertIn('astmoddir => '+lab.CONFIRMED_MODULE_DIR, (root/'asterisk.conf').read_text())

    async def test_failure_after_ticket_before_originate_allows_zero_sessions(self):
        ticket = str(uuid4())
        health = dict(ready=True, active_sessions=0, admissions=0, capacity={},
                      port=9024, call_control='mocked', stt='nova-3', voice='en-US-EmmaNeural',
                      rate='+20%', accepted=0, errors=0)
        requests = []
        async def control(request):
            requests.append(request)
            return {'uuid': ticket} if request['op'] == 'admit' else health.copy()
        report = {}
        with tempfile.TemporaryDirectory() as folder, private_ready(Path(folder)), \
             patch.object(acceptance, 'control', side_effect=control), \
             patch.object(acceptance, 'synthesize', new_callable=AsyncMock, return_value=bytes(320)), \
             patch.object(acceptance, 'UUID', side_effect=ValueError('invalid fixture')):
            with self.assertRaises(ValueError):
                await acceptance.run_native(Path(folder), 'optout', report)
        self.assertIn({'op': 'revoke', 'uuid': ticket}, requests)
        self.assertNotIn(ticket, str(report))
        self.assertEqual(report['cleanup'], 'PASS')
        self.assertEqual(report['gateway_accepted_delta'], 0)
        self.assertNotIn('cleanup_errors', report)

    async def test_busy_gateway_refused_before_speech_or_admission(self):
        with tempfile.TemporaryDirectory() as folder, private_ready(Path(folder)), \
             patch.object(acceptance, 'control', new_callable=AsyncMock,
                          return_value={'ready': True, 'active_sessions': 1}) as control, \
             patch.object(acceptance, 'synthesize', new_callable=AsyncMock) as synth:
            with self.assertRaises(RuntimeError):
                await acceptance.run_native(Path(folder), 'optout', {})
            self.assertEqual(control.await_count, 1)
            synth.assert_not_awaited()

    async def test_startup_only_never_mints_ticket_or_synthesizes(self):
        report = {}
        with tempfile.TemporaryDirectory() as folder, private_ready(Path(folder)) as process, \
             patch.object(acceptance, 'control', new_callable=AsyncMock) as control, \
             patch.object(acceptance, 'synthesize', new_callable=AsyncMock) as synth:
            await acceptance.run_native(Path(folder), 'optout', report, startup_only=True)
        self.assertEqual(report['startup'], 'PASS')
        self.assertEqual(report['cleanup'], 'PASS')
        control.assert_not_awaited()
        synth.assert_not_awaited()
        process.terminate.assert_called_once()

    async def test_child_exit_preserves_cause_without_gateway_cleanup_assertion(self):
        report = {}
        with tempfile.TemporaryDirectory() as folder, private_ready(Path(folder)) as process, \
             patch.object(acceptance, 'control', new_callable=AsyncMock) as control:
            process.returncode = 1
            with self.assertRaises(lab.StartupError):
                await acceptance.run_native(Path(folder), 'optout', report)
        self.assertEqual(report['startup_error']['child_exit_code'], 1)
        self.assertEqual(report['failed_stage'], 'private_asterisk_start')
        self.assertEqual(report['cleanup'], 'PASS')
        control.assert_not_awaited()

    async def test_distribution_version_suffix_is_accepted(self):
        report = {}
        with tempfile.TemporaryDirectory() as folder, private_ready(Path(folder), '18.10.0~dfsg+ubuntu-1'):
            await acceptance.run_native(Path(folder), 'optout', report, startup_only=True)
        self.assertEqual(report['startup'], 'PASS')

    async def test_startup_only_and_greeting_share_transient_readiness(self):
        for startup_only in (True, False):
            report = {}
            with tempfile.TemporaryDirectory() as folder, \
                 private_ready(Path(folder), '18.10.0~dfsg+~cs6.10.40431411-2', ('', 'Asterisk 18.')), \
                 patch.object(acceptance, 'control', new_callable=AsyncMock,
                              return_value={'ready': True, 'active_sessions': 1}) as control:
                if startup_only:
                    await acceptance.run_native(Path(folder), 'greeting', report, startup_only=True)
                    control.assert_not_awaited()
                else:
                    # Deliberately busy AFTER shared startup: no admission/cloud.
                    with self.assertRaises(lab.StartupError) as error:
                        await acceptance.run_native(Path(folder), 'greeting', report)
                    self.assertEqual(error.exception.details['reason'], 'gateway_must_be_idle_on_9024_with_mocked_control')
                self.assertEqual(report['startup'], 'PASS')
                self.assertEqual(report['startup_cli'][0]['classification'], 'empty_response')

    async def test_private_directory_write_failure_is_actionable(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(lab.StartupError) as error:
                lab.validate_private_directories(Path(folder))
            self.assertEqual(error.exception.details['directory'], 'run')
            self.assertEqual(error.exception.details['reason'], 'private_directory_not_writable')

    async def test_cli_timeout_kills_and_reaps_only_its_child(self):
        process = Mock(returncode=None)
        process.communicate = AsyncMock(side_effect=TimeoutError())
        process.wait = AsyncMock(return_value=-9)
        with patch.object(native.asyncio, 'create_subprocess_exec', new_callable=AsyncMock, return_value=process):
            with self.assertRaises(TimeoutError):
                await native.command(Path('/tmp/private/asterisk.conf'), 'core show version')
        process.kill.assert_called_once()
        process.wait.assert_awaited_once()

    async def test_missing_or_unreadable_module_and_missing_dependency(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            with patch.object(lab, 'module_path', return_value=path), \
                 patch.object(lab.os, 'access', return_value=True):
                with self.assertRaises(lab.StartupError) as missing:
                    lab.validate_modules(str(path))
                self.assertEqual(missing.exception.details['module'], lab.MODULES[0]+'.so')
                for module in lab.MODULES:
                    (path/(module+'.so')).write_bytes(b'\x7fELF')
                with patch.object(Path, 'open', side_effect=PermissionError(13, 'synthetic')):
                    with self.assertRaises(lab.StartupError) as denied:
                        lab.validate_modules(str(path))
                    self.assertEqual(denied.exception.details['errno'], 13)
                with patch.object(lab.subprocess, 'run', return_value=Mock(returncode=0, stdout='libmissing.so => not found\n')):
                    with self.assertRaises(lab.StartupError) as dep:
                        lab.validate_modules(str(path))
                    self.assertEqual(dep.exception.details['missing_libraries'], ['libmissing.so'])
                with patch.object(lab.subprocess, 'run', return_value=Mock(returncode=0, stdout='')):
                    self.assertEqual(lab.validate_modules(str(path))['dependency_check'], 'PASS')

    async def test_incorrect_directory_and_traversal_denied(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(lab, 'module_path', return_value=Path(folder)/'absent'):
                with self.assertRaises(lab.StartupError):
                    lab.validate_modules('fixture')
            with patch.object(lab, 'module_path', return_value=Path(folder)), \
                 patch.object(lab.os, 'access', return_value=False):
                with self.assertRaises(lab.StartupError):
                    lab.validate_modules('fixture')
        with self.assertRaises(lab.StartupError):
            lab.module_path('/opt/ast-build-out/modules')

    async def test_diagnostics_do_not_retain_uuid_or_arbitrary_log_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'console.log'
            path.write_text('Permission denied app_audiosocket.so token=PRIVATE '+str(uuid4()))
            summary = lab.diagnostic_summary(path)
            self.assertEqual(summary['categories'], ['permission denied'])
            self.assertNotIn('PRIVATE', str(summary))
            self.assertEqual(summary['mentioned_modules'], ['app_audiosocket.so'])
            with patch.object(Path, 'open', side_effect=PermissionError(13, 'synthetic')):
                self.assertEqual(lab.diagnostic_summary(path)['inspection_errno'], 13)

    async def test_wait_has_a_real_deadline(self):
        with self.assertRaises(TimeoutError):
            await acceptance.wait_until(AsyncMock(return_value=False), .01)


if __name__ == '__main__':
    unittest.main()
