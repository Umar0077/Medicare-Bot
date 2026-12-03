"""Focused aggregate audit and transaction regressions; no native PBX claim."""
import asyncio
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from telephony.module_symbols import audit_symbols,symbols
from telephony.sip_dependencies import ORDER,PRELOAD
from telephony.synthetic_sip import authorization,parse
from scripts.prepare_sip_lab import generate
from scripts.sip_lab_preflight import audit_configuration
from test_synthetic_sip import EndpointFixture


class ClosureTests(unittest.TestCase):
    def test_glibc_ifunc_and_weak_imports_are_classified(self):
        exports,imports=symbols('strlen i 123 4\noptional w\nrequired U\n')
        self.assertIn('strlen',exports);self.assertEqual(imports,{'required'})
    def fixture(self,root,missing=()):
        for name in ORDER:
            if name not in missing:(root/(name+'.so')).write_bytes(b'fixture')
        (root/'asterisk').write_bytes(b'fixture')
    def test_aggregate_multiple_independent_failures_and_transitive_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root,('format_wav',))
            for n in ('candidate_one','candidate_two'):(root/(n+'.so')).write_bytes(b'fixture')
            def run(argv,**kwargs):
                name=Path(argv[-1]).stem
                text=''
                if argv[0]=='ldd' and name=='codec_alaw':text='libmissing.so => not found\n'
                if argv[0]=='nm':
                    text={'res_rtp_asterisk':'ast_sockaddr_to_pj_sockaddr U\n',
                          'res_agi':'ast_speech_create U\n',
                          'app_exec':'nonprefixed_missing U\n',
                          'candidate_one':'ast_speech_create T 1 2\ntransitive_missing U\n',
                          'candidate_two':'transitive_missing T 1 2\n'}.get(name,'')
                return SimpleNamespace(returncode=0,stdout=text)
            with patch('telephony.module_symbols.module_path',side_effect=lambda x:Path(x)),patch('telephony.module_symbols.subprocess.run',side_effect=run):
                report=audit_symbols(root,root/'asterisk')
            reasons=[x['reason'] for x in report['blockers']]
            self.assertIn('binary_unreadable',reasons);self.assertIn('shared_libraries_missing',reasons)
            self.assertEqual({x['module'] for x in report['blockers'] if x['reason']=='unresolved_symbols'}, {'res_agi','res_rtp_asterisk','app_exec'})
            self.assertEqual(report['suggested_modules_not_loaded']['transitive_missing'],['candidate_two'])
            self.assertEqual(len(report['modules']),len(ORDER))
    def test_confirmed_speech_and_pjproject_exports_close_all_eleven_imports(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            names=['ast_speech_'+str(i) for i in range(11)]
            def run(argv,**kwargs):
                text='';name=Path(argv[-1]).stem
                if argv[0]=='nm':
                    if name=='res_speech':text='\n'.join(n+' T 1 2' for n in names)
                    if name=='res_agi':text='\n'.join(n+' U' for n in names)
                    if name=='res_pjproject':text='ast_sockaddr_to_pj_sockaddr T 1 2'
                    if name=='res_rtp_asterisk':text='ast_sockaddr_to_pj_sockaddr U'
                return SimpleNamespace(returncode=0,stdout=text)
            with patch('telephony.module_symbols.module_path',side_effect=lambda x:Path(x)),patch('telephony.module_symbols.subprocess.run',side_effect=run):
                report=audit_symbols(root,root/'asterisk')
            self.assertFalse(report['blockers'])
            self.assertEqual(len(report['modules']['res_agi']['module_symbol_providers']),11)
            self.assertLess(ORDER.index('res_speech'),ORDER.index('res_agi'))
            self.assertEqual(PRELOAD[:2],('res_sorcery_config','res_pjproject'))
    def test_configuration_reports_both_roles_without_secrets(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            root=(Path(d)/'private').resolve();generate(root,'/usr/lib/x86_64-linux-gnu/asterisk/modules',sys.executable)
            (root/'bot/rtp.conf').write_text('[general]\nrtpstart=10000\n')
            (root/'return/sip.conf').write_text('allowguest=yes\n')
            with patch('scripts.sip_lab_preflight.sys.platform','win32'):
                report=audit_configuration(root,'/usr/lib/x86_64-linux-gnu/asterisk/modules',sys.executable,probe_ports=False)
            files={x.get('file','').replace('\\','/') for x in report['blockers']}
            self.assertIn('bot/rtp.conf',files);self.assertIn('return/sip.conf',files)
            self.assertNotIn((root/'sip.secret').read_text(),str(report))


class TransactionTests(EndpointFixture):
    async def test_wrong_ack_and_cancel_do_not_end_owned_dialog(self):
        self.closer.answer_delay=1
        self.proxy.dial_closer()
        await asyncio.wait_for(self.closer.ringing.wait(),2)
        fields=dict(self.proxy.closer);fields['cseq']='999 CANCEL'
        self.proxy.send('CANCEL sip:LAB_CLOSER@127.0.0.1:15063 SIP/2.0',fields,address=('127.0.0.1',15063))
        fields['cseq']='999 ACK'
        self.proxy.send('ACK sip:LAB_CLOSER@127.0.0.1:15063 SIP/2.0',fields,address=('127.0.0.1',15063))
        await asyncio.sleep(.05)
        self.assertFalse(self.closer.ended.is_set());self.assertFalse(self.closer.acked)
        self.closer.ended.set() # Test teardown; not a native result.
    async def test_cancel_sent_when_invite_task_cancelled(self):
        # A proxy that responds provisionally but never answers or authenticates.
        original=self.proxy.datagram_received;seen=[]
        def receive(data,address):
            first,h,body=parse(data);seen.append(first.split()[0])
            if first.startswith('INVITE'):self.proxy.response(h,180,'Ringing')
            elif first.startswith('CANCEL'):
                self.proxy.response(h,200,'OK')
                h=dict(h);h['cseq']=h['cseq'].split()[0]+' INVITE'
                self.proxy.response(h,487,'Request Terminated')
            else:original(data,address)
        self.proxy.datagram_received=receive
        task=asyncio.create_task(self.caller.invite_call('d'*64))
        await asyncio.sleep(.05);task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        self.assertIn('CANCEL',seen);self.assertIn('ACK',seen)
        self.assertFalse(self.caller.failure)
    async def test_zero_rtp_padding_rejected(self):
        await self.caller.invite_call('d'*64)
        before=self.caller.rx_packets
        self.caller.on_rtp(struct.pack('!BBHII',0xa0,0,1,1,42)+b'\x00',self.caller.remote)
        self.assertEqual(self.caller.rx_packets,before)
    async def test_digest_token_fields_not_quoted(self):
        value=authorization({'username':'LAB_PARTICIPANT','qop':'auth','nc':'00000001','algorithm':'MD5'})
        self.assertIn('qop=auth',value);self.assertIn('nc=00000001',value)
        self.assertIn('username="LAB_PARTICIPANT"',value)


class NativeReadinessFixtures(unittest.IsolatedAsyncioTestCase):
    async def test_complete_shared_validator_accepts_supported_cli_fixture(self):
        from scripts.check_sip_lab import check,translation_path
        import sys
        with tempfile.TemporaryDirectory() as d:
            root=(Path(d)/'private').resolve();generate(root,'/usr/lib/x86_64-linux-gnu/asterisk/modules',sys.executable)
            async def cli(config,operation):
                if operation=='core show version':return 'Asterisk 18.10.0~dfsg+~cs6.10.40431411-2 built fixture\n'
                if operation=='core waitfullybooted':return 'Asterisk has fully booted.\n'
                if operation.startswith('module show like '):return operation.split()[-1]+' fixture 0 Running core\n'
                if operation=='core show channels':return '0 active channels\n'
                if operation.startswith('core show translation paths '):
                    src=operation.split()[-2]
                    return '\n'.join(f'{src}:8000 To {dst}:8000 : ({src}@8000)->({dst}@8000)' for dst in ('ulaw','alaw','slin') if src!=dst)
                return 'AGI(lisa_agi.py,claim) Dial(SIP/LAB_RETURN/25003,20) Dial(SIP/LAB_BOT/79791,20) Dial(SIP/LAB_CLOSER,20)'
            with patch('scripts.check_sip_lab.command',side_effect=cli):
                result=await check(root)
            self.assertEqual(result['status'],'PASS_PRIVATE_STARTUP_ONLY')
            self.assertEqual(len(result['instances']['return']['module_checks']),17)
        self.assertFalse(translation_path('ulaw:8000 To slin:8000 : No Translation Path','ulaw','slin'))
        self.assertFalse(translation_path('ulaw:8000 To slin:16000 : (ulaw@8000)->(slin@16000)','ulaw','slin'))


if __name__=='__main__':unittest.main()
