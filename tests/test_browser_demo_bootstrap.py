from pathlib import Path
import tempfile
import unittest
from scripts.run_browser_demo import configure_service, LOCKED


class BrowserDemoBootstrapTests(unittest.TestCase):
    def test_credentials_and_locked_isolated_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);creds=root/'credentials';creds.mkdir()
            for name in ('deepgram','deepgram_tts','campaign_admin'):(creds/name).write_text('fictional-key')
            env={'CREDENTIALS_DIRECTORY':str(creds)}
            configure_service(root,env)
            self.assertEqual(env['DEEPGRAM_API_KEY'],'fictional-key')
            self.assertEqual(env['DEEPGRAM_TTS_API_KEY'],'fictional-key')
            for key,value in LOCKED.items():self.assertEqual(env[key],value)
            self.assertEqual(env['OPENROUTER_API_KEY'],'')

    def test_rejects_live_control_dotenv_and_missing_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with self.assertRaisesRegex(ValueError,'unsupported_setting'):
                configure_service(root,{'TELEPHONY_ENABLED':'true'})
            with self.assertRaisesRegex(ValueError,'missing_credentials_directory'):
                configure_service(root,{})
            (root/'.env').write_text('fictional=true')
            with self.assertRaisesRegex(ValueError,'must_not_contain_dotenv'):
                configure_service(root,{})

    def test_invalid_secret_is_not_exported_or_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'deepgram').write_text('private-value\ninjected')
            env={'CREDENTIALS_DIRECTORY':str(root)}
            with self.assertRaises(ValueError) as raised:configure_service(root,env)
            self.assertNotIn('private-value',str(raised.exception))
            self.assertNotIn('DEEPGRAM_API_KEY',env)

    def test_unit_has_no_credential_prestart_and_no_shared_runtime_paths(self):
        text=Path('deploy/browser-demo/voicebot-browser-demo.service').read_text()
        self.assertNotIn('ExecStartPre=',text)
        self.assertNotIn('/opt/medicare-lab/voicebot/',text)
        self.assertIn('User=voicebot-demo',text)
        self.assertIn('ProtectSystem=strict',text)
        self.assertNotIn('9024',text)
