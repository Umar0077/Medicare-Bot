import io
import unittest
from unittest.mock import patch
from scripts import sip_lab_agi as agi
from telephony.sip_diagnostics import classify_private_log

class AgiEnvironmentTests(unittest.TestCase):
    def test_empty_native_accountcode_and_colon_value(self):
        env=agi.read_environment(io.StringIO('agi_accountcode: \nagi_request: agi:test\nagi_arg_1: claim\n\n'))
        self.assertEqual(env['agi_accountcode'],'')
        self.assertEqual(env['agi_request'],'agi:test')
        self.assertEqual(env['agi_arg_1'],'claim')

    def test_malformed_duplicate_truncated_and_oversized_fail_closed(self):
        for source in ('agi_accountcode: \n', 'broken\n\n', 'agi_arg_1: claim\nagi_arg_1: route\n\n', 'x'*4096, ''.join(f'agi_x{i}: value\n' for i in range(80))):
            with self.subTest(source=source[:20]), self.assertRaises(ValueError):
                agi.read_environment(io.StringIO(source))

    def test_empty_native_field_reaches_authenticated_claim(self):
        commands=[]
        env=io.StringIO('agi_uniqueid: 123.4\nagi_accountcode: \nagi_arg_1: claim\n\n')
        with patch.object(agi.sys,'stdin',env), patch.object(agi,'command',side_effect=lambda s: commands.append(s)), patch.object(agi,'variable',return_value='a'*64), patch.object(agi,'rpc',return_value={'handle':'b'*64,'media_uuid':'00000000-0000-0000-0000-000000000001'}) as rpc:
            agi.main()
        rpc.assert_called_once_with({'op':'claim','ticket':'a'*64,'uniqueid':'123.4'})
        self.assertEqual(commands[0],'SET VARIABLE LISA_OK 0')
        self.assertEqual(commands[-1],'SET VARIABLE LISA_OK 1')

    def test_claim_failure_never_sets_allow(self):
        commands=[]
        env=io.StringIO('agi_uniqueid: 123.4\nagi_accountcode: \nagi_arg_1: claim\n\n')
        with patch.object(agi.sys,'stdin',env), patch.object(agi,'command',side_effect=lambda s: commands.append(s)), patch.object(agi,'variable',return_value='a'*64), patch.object(agi,'rpc',side_effect=ValueError('admission_rejected')), self.assertRaises(ValueError):
            agi.main()
        self.assertNotIn('SET VARIABLE LISA_OK 1',commands)

    def test_safe_stasis_and_agi_classification(self):
        r=classify_private_log("Unable to load config file 'stasis.conf'\nLISA_AGI_STAGE initialized\nIsolated AGI denied secret=hidden")
        self.assertTrue(r['stasis_configuration_missing'])
        self.assertEqual(r['agi_stages'],['initialized'])
        self.assertTrue(r['agi_denied'])
        self.assertNotIn('hidden',str(r))

    def test_auth_reason_exports_code_without_identity(self):
        r=classify_private_log('NOTICE: chan_sip.c:18374 Failed to authenticate device PRIVATE_ID for INVITE, code = -1')
        self.assertEqual(r['invite_auth_failure_codes'],[-1])
        self.assertNotIn('PRIVATE_ID',str(r))
