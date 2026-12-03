"""SIP rejection evidence regressions; emulated UDP PBX, not native execution."""
import asyncio
import hashlib
import json
import unittest
from telephony.synthetic_sip import parse,digest_fields,sdp
from telephony.sip_diagnostics import classify_private_log,peer_summary
from test_synthetic_sip import EndpointFixture,SECRET


class AuthenticationEvidenceTests(EndpointFixture):
    def legacy_proxy(self,final=200,challenge=True):
        original=self.proxy.datagram_received
        self.digest_valid=False
        def received(data,address):
            first,h,body=parse(data)
            if address[1]!=15062 or not first.startswith('INVITE'):
                return original(data,address)
            if challenge and 'authorization' not in h:
                self.proxy.response(h,401,'Unauthorized',{'www-authenticate':'Digest algorithm=MD5, realm="asterisk", nonce="12345678"'})
                return
            if 'authorization' in h:
                f=digest_fields(h['authorization'])
                # Independent reference for chan_sip 18.10's legacy no-qop formula.
                H=lambda value:hashlib.md5(value.encode(),usedforsecurity=False).hexdigest()
                expected=H(H('LAB_PARTICIPANT:asterisk:'+SECRET)+':12345678:'+H('INVITE:sip:79791@127.0.0.1:15061'))
                self.digest_valid=f['response']==expected and f['username']=='LAB_PARTICIPANT' and 'qop' not in f
                if not self.digest_valid:self.proxy.response(h,403,'Forbidden');return
            self.proxy.caller=h
            if final==200:self.proxy.response(h,200,'OK',{'contact':'<sip:79791@127.0.0.1:15061>','content-type':'application/sdp'},sdp(24110))
            else:self.proxy.response(h,final,'Forbidden')
        self.proxy.datagram_received=received
    async def test_chan_sip_legacy_digest_succeeds_without_auth_changes(self):
        self.legacy_proxy()
        await self.caller.invite_call('d'*64)
        self.assertTrue(self.digest_valid)
        self.assertIsNone(self.caller.rejection)
        self.assertTrue(any(e.get('digest_mode')=='md5_legacy' for e in self.caller.sip_evidence))
    async def test_403_after_valid_digest_does_not_claim_wrong_password(self):
        self.legacy_proxy(final=403)
        with self.assertRaisesRegex(ValueError,'caller_invite_rejected_403'):await self.caller.invite_call('d'*64)
        self.assertTrue(self.digest_valid)
        self.assertEqual(self.caller.rejection['phase'],'after_digest_retry')
        self.assertEqual(self.caller.rejection['cause'],'not_established_by_status_code')
        encoded=json.dumps([self.caller.sip_evidence,self.caller.rejection])
        for forbidden in (SECRET,'d'*64,'12345678',self.caller.call_id,self.caller.tag,'username=','response=','realm='):
            self.assertNotIn(forbidden,encoded)
        self.assertEqual(self.caller.rejection['challenge_count'],1)
    async def test_403_before_challenge_has_distinct_stage(self):
        self.legacy_proxy(final=403,challenge=False)
        with self.assertRaisesRegex(ValueError,'caller_invite_rejected_403'):await self.caller.invite_call('d'*64)
        self.assertEqual(self.caller.rejection['phase'],'before_digest_challenge')
        self.assertEqual(self.caller.rejection['challenge_count'],0)
    async def test_wrong_branch_response_is_ignored(self):
        self.legacy_proxy()
        original=self.proxy.datagram_received
        def received(data,address):
            first,h,body=parse(data)
            if first.startswith('INVITE'):
                wrong=dict(h);wrong['via']='SIP/2.0/UDP 127.0.0.1:15062;branch=z9hG4bKWRONG'
                self.proxy.response(wrong,403,'Forbidden')
            original(data,address)
        self.proxy.datagram_received=received
        await self.caller.invite_call('d'*64)
        self.assertTrue(self.caller.connected.is_set())
        self.assertTrue(any(x['event']=='response_wrong_transaction' for x in self.caller.sip_evidence))


class SanitizedDiagnosticTests(unittest.TestCase):
    def test_loader_source_false_positive_is_not_module_failure(self):
        result=classify_private_log('ERROR[123]: loader.c:100 log: Unrelated startup issue secret=DO_NOT_EXPORT\n')
        self.assertEqual(result['legacy_load_pattern_matches'],1)
        self.assertEqual(result['load_failure'],0)
        self.assertEqual(result['errors'],1)
        self.assertEqual(result['findings'][0]['category'],'unclassified_warning_or_error')
        self.assertNotIn('DO_NOT_EXPORT',json.dumps(result))
    def test_real_module_and_configuration_failure_remain_visible(self):
        text=("ERROR[1]: loader.c:20 load: Error loading module 'res_example.so': undefined symbol: hidden_symbol\n"
              "WARNING[2]: config.c:30 load: Unable to load config file 'private.conf'\n")
        result=classify_private_log(text)
        self.assertEqual(result['load_failure'],1);self.assertEqual(result['undefined_symbol'],1)
        self.assertEqual(result['configuration_load_failure'],1)
        self.assertEqual(result['warnings'],1);self.assertEqual(result['errors'],1)
        self.assertNotIn('hidden_symbol',json.dumps(result))
    def test_peer_report_exports_only_comparisons(self):
        text='''  * Name : LAB_PARTICIPANT
  Addr->IP : 127.0.0.1:15062
  Context : lab-call
  Prim.Transp. : UDP
  Allowed.Trsp : UDP
  Secret : <Set>
  Remote Secret : <Set>
  Useragent : SENSITIVE_UNTRUSTED_VALUE
'''
        report=peer_summary(text,'LAB_PARTICIPANT',15062,'lab-call')
        self.assertTrue(all(report.values()))
        self.assertNotIn('SENSITIVE_UNTRUSTED_VALUE',json.dumps(report))
        self.assertFalse(peer_summary(text.replace('15062','5060'),'LAB_PARTICIPANT',15062,'lab-call')['expected_address_match'])
        self.assertFalse(peer_summary('Peer not found','LAB_PARTICIPANT',15062,'lab-call')['peer_found'])


if __name__=='__main__':unittest.main()
