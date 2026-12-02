import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'deploy/systemd'/f'{name}.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
launcher=module('run_lab');health=module('healthcheck')


class LabServiceTests(unittest.TestCase):
    def credentials(self,directory):
        for name,value in [('deepgram','synthetic-key'),('campaign_admin','synthetic-admin'),('openrouter','')]:
            (directory/name).write_text(value)
        return {'CREDENTIALS_DIRECTORY':str(directory)}

    def test_credential_loading_and_locked_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);env=self.credentials(root);launcher.configure(root,env)
            self.assertEqual(env['DEEPGRAM_API_KEY'],'synthetic-key')
            self.assertEqual(env['OPENROUTER_API_KEY'],'')
            for key,value in launcher.LOCKED.items():self.assertEqual(env[key],value)

    def test_live_flags_and_dotenv_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for flag in ('TELEPHONY_ENABLED','AMI_ENABLED','VICIDIAL_ENABLED','TELEPHONY_ALLOW_LIVE_CONTROL'):
                env=self.credentials(root);env[flag]='true'
                with self.subTest(flag=flag),self.assertRaises(ValueError):launcher.configure(root,env)
            (root/'.env').write_text('STT_PROVIDER=unexpected')
            with self.assertRaisesRegex(ValueError,'Project .env'):launcher.configure(root,self.credentials(root))

    def test_credential_failures_do_not_expose_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for value in ('','REPLACE_SECRET','synthetic-secret\nsecond-line','x'*8193):
                env=self.credentials(root);(root/'deepgram').write_text(value)
                with self.assertRaises(ValueError) as caught:launcher.configure(root,env)
                if value:self.assertNotIn(value,str(caught.exception))

    def test_health_checks_identity_readiness_and_no_redirects(self):
        class Response:
            status=200
            def __init__(self,data):self.data=data
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,size):return json.dumps(self.data).encode()
        healthy={'status':'ok','service':'lisa-medicare-voicebot'}
        ready={'ready':True,'deepgram_key_configured':True,'stt_model_loaded':True,'stt_requested_provider':'deepgram','stt_requested_model':'nova-3'}
        with patch.object(health.urllib.request,'build_opener') as factory:
            factory.return_value.open.side_effect=[Response(healthy),Response(ready)]
            health.check()
            self.assertEqual([c.args[0] for c in factory.return_value.open.call_args_list],['http://127.0.0.1:8380/health','http://127.0.0.1:8380/ready'])
            factory.return_value.open.side_effect=[Response(healthy),Response({**ready,'stt_model_loaded':False})]
            with self.assertRaises(ValueError):health.check()
        with self.assertRaises(ValueError):health.NoRedirect().redirect_request(None,None,None,None,None,None)

    def test_unit_is_dedicated_and_has_no_production_service_operations(self):
        unit=(ROOT/'deploy/systemd/medicare-voicebot-lab.service').read_text()
        for value in ('User=medicare-lab','Group=medicare-lab','ProtectSystem=strict','NoNewPrivileges=true',
                      'RestartPreventExitStatus=78','MemoryMax=2G','LimitCORE=0','LoadCredential=deepgram:'):
            self.assertIn(value,unit)
        for value in ('User=root','asterisk.service','docker.sock','ExecStart=/bin/sh','DEEPGRAM_API_KEY='):
            self.assertNotIn(value,unit)
