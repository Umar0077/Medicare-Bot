"""systemd 249 credential declaration compatibility; no service operations."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from scripts.sip_lab_preflight import audit_units,cat_credentials,exact_credentials

UNIT='/etc/systemd/system/lisa-sip-lab.service'
DROP='/etc/systemd/system/lisa-sip-lab.service.d/50-credentials.conf'
BASE='[Service]\nLoadCredential=deepgram:/etc/lisa-sip-lab/deepgram\nLoadCredential=ami:/etc/lisa-sip-lab/ami\n'


class CredentialTests(unittest.TestCase):
    def audit(self,body=None,cat_code=0,**overrides):
        values=dict(User='lisa-sip-lab',Group='lisa-sip-lab',NoNewPrivileges='yes',ProtectSystem='strict',ProtectHome='yes',
            PrivateTmp='yes',ProtectKernelTunables='yes',ProtectKernelModules='yes',ProtectControlGroups='yes',
            RestrictSUIDSGID='yes',LockPersonality='yes',CapabilityBoundingSet='',UMask='0077',LimitNOFILE='256',
            TasksMax='64',MemoryMax='2147483648',ActiveState='inactive',Restart='no',
            ExecStart='scripts/sip_lab_service.py --allow-local-return',RestrictAddressFamilies='AF_UNIX AF_INET AF_INET6',
            LoadCredential='[unprintable]',FragmentPath=UNIT,DropInPaths='',NeedDaemonReload='no')
        values.update(overrides)
        def run(argv,**kwargs):
            if argv[1]=='show':return SimpleNamespace(returncode=0,stdout='\n'.join(k+'='+v for k,v in values.items()))
            self.assertEqual(argv,['systemctl','cat','--no-pager','lisa-sip-lab.service'])
            return SimpleNamespace(returncode=cat_code,stdout=body if body is not None else '# '+UNIT+'\n'+BASE)
        with patch('scripts.sip_lab_preflight.subprocess.run',side_effect=run) as mock:
            result=audit_units()
        return result,mock.call_count
    def test_systemd_249_unprintable_uses_installed_unit(self):
        report,calls=self.audit()
        self.assertFalse(report['blockers']);self.assertEqual(calls,2)
        self.assertEqual(report['restriction_checks']['credential_declaration_source'],'systemctl_cat')
    def test_repository_declarations_match(self):
        content=Path('deploy/sip-lab/lisa-sip-lab.service').read_text()
        self.assertTrue(cat_credentials('# '+UNIT+'\n'+content,[UNIT]))
    def test_missing_declarations_block(self):
        for body in ('[Service]\n','[Service]\nLoadCredential=ami:/etc/lisa-sip-lab/ami\n'):
            with self.subTest(body=body):self.assertTrue(self.audit('# '+UNIT+'\n'+body)[0]['blockers'])
    def test_incorrect_path_not_substring_match(self):
        report,_=self.audit('# '+UNIT+'\n'+BASE.replace('/deepgram\n','/deepgram-backup\n'))
        self.assertTrue(report['blockers'])
    def test_extra_mapping_blocked(self):
        self.assertTrue(self.audit('# '+UNIT+'\n'+BASE+'LoadCredential=extra:/etc/extra\n')[0]['blockers'])
    def test_dropin_reset_requires_complete_replacement(self):
        prefix='# '+UNIT+'\n'+BASE+'\n# '+DROP+'\n[Service]\nLoadCredential=\n'
        self.assertTrue(self.audit(prefix+'LoadCredential=ami:/etc/lisa-sip-lab/ami\n',DropInPaths=DROP)[0]['blockers'])
        self.assertFalse(self.audit(prefix+BASE,DropInPaths=DROP)[0]['blockers'])
    def test_conflicting_duplicate_not_last_wins(self):
        text='# '+UNIT+'\n'+BASE+'\n# '+DROP+'\n[Service]\nLoadCredential=ami:/tmp/wrong\n'
        self.assertTrue(self.audit(text,DropInPaths=DROP)[0]['blockers'])
        text+='LoadCredential=ami:/etc/lisa-sip-lab/ami\n'
        self.assertTrue(self.audit(text,DropInPaths=DROP)[0]['blockers'])
    def test_identical_duplicate_and_later_reset(self):
        text='# '+UNIT+'\n'+BASE+'LoadCredential=ami:/etc/lisa-sip-lab/ami\n'
        self.assertTrue(cat_credentials(text,[UNIT]))
        self.assertTrue(cat_credentials(text+'LoadCredential=ami:/bad\nLoadCredential=\n'+BASE,[UNIT]))
    def test_comments_sections_whitespace_and_continuation(self):
        text=('# '+UNIT+'\n[Unit]\nLoadCredential=wrong:/bad\n'
              '# LoadCredential=wrong:/bad\n[Service]\n'
              ' LoadCredential = \\\n# continuation comment\n; another comment\n deepgram:/etc/lisa-sip-lab/deepgram\n'
              'LoadCredential = ami:/etc/lisa-sip-lab/ami\n')
        self.assertTrue(cat_credentials(text,[UNIT]))
        self.assertFalse(cat_credentials(text.replace('ami:/etc/lisa-sip-lab/ami','ami:/etc/lisa-sip-lab/ami # not an inline comment'),[UNIT]))
    def test_dropin_section_does_not_leak_between_files(self):
        text='# '+UNIT+'\n'+BASE+'# '+DROP+'\nLoadCredential=ami:/bad\n'
        # Outside a section in its own fragment, systemd ignores this assignment.
        self.assertTrue(cat_credentials(text,[UNIT,DROP]))
    def test_missing_or_reordered_fragments_fail_closed(self):
        for text in ('# '+UNIT+'\n'+BASE,'# '+DROP+'\n[Service]\n# '+UNIT+'\n'+BASE):
            self.assertTrue(self.audit(text,DropInPaths=DROP)[0]['blockers'])
    def test_reload_needed_not_accepted_or_automatically_reloaded(self):
        report,calls=self.audit(NeedDaemonReload='yes')
        self.assertTrue(report['blockers']);self.assertEqual(calls,1)
    def test_printable_property_uses_exact_validation(self):
        correct='deepgram:/etc/lisa-sip-lab/deepgram ami:/etc/lisa-sip-lab/ami'
        report,calls=self.audit(LoadCredential=correct)
        self.assertFalse(report['blockers']);self.assertEqual(calls,1)
        self.assertTrue(self.audit(LoadCredential=correct+' extra:/bad')[0]['blockers'])
    def test_unreadable_cat_and_timeout_fail_closed_without_content(self):
        secret='SENSITIVE_FIXTURE_NOT_FOR_REPORT'
        report,_=self.audit('# '+UNIT+'\n'+BASE+'SetCredential=anything:'+secret+'\n')
        self.assertNotIn(secret,json.dumps(report))
        # A failed cat must never pass based on partial stdout.
        self.assertTrue(self.audit(cat_code=1)[0]['blockers'])
        with patch('scripts.sip_lab_preflight.subprocess.run',side_effect=subprocess.TimeoutExpired('systemctl',10)):
            self.assertTrue(audit_units()['blockers'])
    def test_overriding_dropin_wrong_replacement_and_reset_only_fail(self):
        prefix='# '+UNIT+'\n'+BASE+'# '+DROP+'\n[Service]\nLoadCredential=\n'
        for suffix in ('',BASE.replace('/etc/lisa-sip-lab/ami','/tmp/ami')):
            self.assertTrue(self.audit(prefix+suffix,DropInPaths=DROP)[0]['blockers'])
    def test_no_expansion_or_include_guessing(self):
        for value in ('ami:%d/ami','"ami:/etc/lisa-sip-lab/ami"','ami:/etc/lisa-sip-lab/../lisa-sip-lab/ami'):
            self.assertFalse(exact_credentials(['deepgram:/etc/lisa-sip-lab/deepgram',value]))
        with self.assertRaises(ValueError):cat_credentials('# '+UNIT+'\n'+BASE+'.include /some/file\n',[UNIT])


if __name__=='__main__':unittest.main()
