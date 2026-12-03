import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from telephony import asterisk_lab as lab

UBUNTU = '18.10.0~dfsg+~cs6.10.40431411-2'


def response(root, operation):
    if operation == 'core show version':
        return 'Asterisk '+UBUNTU+' built by fixture\n'
    if operation == 'core show settings':
        return lab.CONFIRMED_MODULE_DIR+' '+str(root/'run')
    if operation.startswith('module show like '):
        return operation.split()[-1]+' fixture 0 Running\n'
    return 'AudioSocket( Playback('


class ReadinessTests(unittest.IsolatedAsyncioTestCase):
    def test_status_and_channel_count_do_not_use_substring_matches(self):
        self.assertTrue(lab.module_running('app_audiosocket.so AudioSocket 0 Running core\n', 'app_audiosocket'))
        self.assertFalse(lab.module_running('app_audiosocket.so AudioSocket 0 Not Running core\n', 'app_audiosocket'))
        self.assertTrue(lab.no_active_channels('0 active channels\n0 active calls\n'))
        self.assertFalse(lab.no_active_channels('10 active channels\n'))

    def test_actual_ubuntu_version_and_incomplete_responses(self):
        self.assertEqual(lab.classify_version('Asterisk '+UBUNTU+' built by fixture\n'),
                         {'classification': 'supported_version', 'version': UBUNTU})
        for text in ('', 'Asterisk 18.', 'Asterisk '+UBUNTU, "No such command 'core show version'", 'starting...'):
            self.assertNotIn(lab.classify_version(text)['classification'], ('supported_version', 'unsupported_version'))
        for version in ('18.10.1', '18.10.01', '20.1.0', '17.10.0'):
            self.assertEqual(lab.classify_version('Asterisk '+version+' built by fixture\n')['classification'], 'unsupported_version')

    async def test_transient_version_and_module_output_recover_with_statuses(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'run').mkdir()
            (root/'run/asterisk.ctl').touch()
            versions = iter(['', 'Asterisk 18.', "No such command 'core show version'", None, None])
            attempts = 0
            module_pending = True
            async def cli(config, operation):
                nonlocal attempts, module_pending
                if operation == 'core show version':
                    attempts += 1
                    if attempts <= 3:
                        return next(versions)
                    if attempts == 4:
                        raise lab.StartupError('private_cli_failed', cli_exit_code=1)
                    if attempts == 5:
                        raise TimeoutError()
                if operation.startswith('module show like ') and module_pending:
                    module_pending = False
                    return '0 modules loaded'
                return response(root, operation)
            report = {}
            await lab.validate_startup(Mock(returncode=None), root, lab.CONFIRMED_MODULE_DIR, cli, report)
            classes = [x['classification'] for x in report['startup_cli']]
            self.assertIn('empty_response', classes)
            self.assertIn('cli_timeout', classes)
            self.assertIn({'operation': 'core show version', 'classification': 'cli_nonzero_exit', 'cli_exit_code': 1}, report['startup_cli'])
            self.assertIn('configuration_not_ready', classes)
            self.assertEqual(report['asterisk_version'], UBUNTU)
            self.assertFalse(report['startup_pending_checks'])
            self.assertGreaterEqual(attempts, 7)

    async def test_complete_incompatible_version_rejected_immediately(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'run').mkdir()
            (root/'run/asterisk.ctl').touch()
            cli = AsyncMock(return_value='Asterisk 20.1.0 built by fixture\n')
            with self.assertRaises(lab.StartupError) as error:
                await lab.validate_startup(Mock(returncode=None), root, lab.CONFIRMED_MODULE_DIR, cli, {})
            self.assertEqual(error.exception.details['reason'], 'private_asterisk_version_mismatch')
            cli.assert_awaited_once()

    async def test_socket_missing_and_permanent_bad_module_fail_bounded(self):
        original_timeout = asyncio.timeout
        for socket_exists in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root/'run').mkdir()
                if socket_exists:
                    (root/'run/asterisk.ctl').touch()
                async def cli(config, operation):
                    return '0 modules loaded' if operation.startswith('module show') else response(root, operation)
                report = {}
                with patch.object(lab.asyncio, 'timeout', side_effect=lambda seconds: original_timeout(.03)) as deadline:
                    with self.assertRaises(lab.StartupError) as error:
                        await lab.validate_startup(Mock(returncode=None), root, lab.CONFIRMED_MODULE_DIR, cli, report)
                deadline.assert_called_once_with(15)
                self.assertEqual(error.exception.details['reason'], 'private_startup_deadline_exceeded')
                if socket_exists:
                    self.assertIn('module show like app_audiosocket.so', report['startup_pending_checks'])

    async def test_cleanup_sigkill_attributed_to_runner(self):
        process = Mock(returncode=None)
        process.wait = AsyncMock(side_effect=[TimeoutError(), -9])
        process.kill.side_effect = lambda: setattr(process, 'returncode', -9)
        evidence = await lab.stop_private(process)
        self.assertTrue(evidence['sigterm_sent'])
        self.assertTrue(evidence['sigkill_sent'])
        self.assertIsNone(evidence['exit_before_cleanup'])
        self.assertEqual(evidence['final_exit_code'], -9)
        self.assertEqual(evidence['exit_attribution'], 'runner_sigkill_sent')

    async def test_existing_sigkill_never_attributed_to_runner(self):
        process = Mock(returncode=-9)
        evidence = await lab.stop_private(process)
        process.kill.assert_not_called()
        process.terminate.assert_not_called()
        self.assertEqual(evidence['exit_attribution'], 'unexpected_exit_before_cleanup')

    async def test_exit_during_cli_is_not_readiness_success(self):
        process = Mock(returncode=None)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'run').mkdir()
            (root/'run/asterisk.ctl').touch()
            async def cli(config, operation):
                process.returncode = -9
                return response(root, operation)
            with self.assertRaises(lab.StartupError) as error:
                await lab.validate_startup(process, root, lab.CONFIRMED_MODULE_DIR, cli, {})
            self.assertEqual(error.exception.details['child_exit_code'], -9)

    def test_warning_categories_are_correlated_without_raw_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'console.log'
            path.write_text('WARNING loader.c: Unable to load app_audiosocket.so PRIVATE_SECRET\n'
                            'ERROR config.c: failed to read cdr.conf PRIVATE_SECRET\n')
            report = lab.diagnostic_summary(path)
            self.assertTrue(report['warnings_require_review'])
            self.assertEqual(report['warning_records'][0]['required_modules'], ['app_audiosocket.so'])
            self.assertEqual(report['warning_records'][1]['config_files'], ['cdr.conf'])
            self.assertNotIn('PRIVATE_SECRET', str(report))


if __name__ == '__main__':
    unittest.main()
