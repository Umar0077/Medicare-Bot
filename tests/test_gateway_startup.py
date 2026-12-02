"""Startup validation must run in ExecStart, where systemd 249 loads credentials."""
import importlib.util
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from telephony import preflight
from voicebot import smart_mic


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('gateway_startup', ROOT / 'deploy/internal-gateway/run.py')
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)


class GatewayStartupTests(unittest.TestCase):
    def invoke(self, env, asset_error=None):
        previous = logging.root.manager.disable
        try:
            with patch.dict(os.environ, env, clear=True), \
                 patch.object(startup.sys, 'argv', ['run.py']), \
                 patch.object(startup.sys, 'platform', 'linux'), \
                 patch.object(startup.os, 'geteuid', return_value=123, create=True), \
                 patch.object(preflight, 'validate_required_assets', side_effect=asset_error) as assets, \
                 patch.object(smart_mic, 'SileroVAD') as vad, \
                 patch.object(startup, 'serve', new_callable=AsyncMock) as serve:
                result = startup.main()
                return result, assets.call_count, vad.call_count, serve.await_count
        finally:
            logging.disable(previous)

    def test_main_rejects_missing_credentials_before_assets_or_listeners(self):
        self.assertEqual(self.invoke({'GATEWAY_ENABLED': 'yes'}), (78, 0, 0, 0))

    def test_main_rejects_empty_credential_before_listeners(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'deepgram').write_text('')
            self.assertEqual(self.invoke({'GATEWAY_ENABLED': 'yes', 'CREDENTIALS_DIRECTORY': folder}), (78, 0, 0, 0))

    def test_main_still_validates_assets_and_vad_before_serving(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'deepgram').write_text('fictional-unit-test-key')
            env = {'GATEWAY_ENABLED': 'yes', 'CREDENTIALS_DIRECTORY': folder}
            self.assertEqual(self.invoke(env, ValueError('synthetic asset failure')), (78, 1, 0, 0))
            self.assertEqual(self.invoke(env), (0, 1, 1, 1))

    def test_main_requires_explicit_activation(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'deepgram').write_text('fictional-unit-test-key')
            self.assertEqual(self.invoke({'CREDENTIALS_DIRECTORY': folder}), (78, 1, 1, 0))

    def test_unit_uses_main_process_credentials_and_configuration_exit_status(self):
        unit = (ROOT / 'deploy/internal-gateway/medicare-telephone-gateway.service').read_text()
        self.assertNotIn('ExecStartPre=', unit)
        self.assertIn('LoadCredential=deepgram:', unit)
        self.assertIn('RestartPreventExitStatus=78', unit)
        self.assertIn('User=medicare-gateway', unit)
        self.assertIn('ProtectSystem=strict', unit)
        self.assertIn('UMask=0077', unit)
