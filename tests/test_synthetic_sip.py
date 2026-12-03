import asyncio
import struct
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from telephony.synthetic_sip import (SyntheticEndpoint,Receiver,parse,sdp,media_address,
    digest_fields,digest_response,md5)
from telephony.caller_guard import CallerGuard
from telephony.module_symbols import symbols,unresolved
from scripts.prepare_sip_lab import module_configuration
from scripts.prepare_sip_lab import generate
from telephony.asterisk_lab import module_running
from voicebot.stt import STTResult

SECRET='a'*48


class Proxy(asyncio.DatagramProtocol):
    """Explicit emulated private PBX, not native Asterisk evidence."""
    def __init__(self):
        self.caller=None;self.closer=None;self.closer_up=False;self.authorized=False
        self.nonce='b'*32;self.rtp=None
        self.closed=asyncio.Event()
    def connection_made(self,transport):self.transport=transport
    def connection_lost(self,exc):self.closed.set()
    def send(self,first,h,body=b'',address=('127.0.0.1',15062)):
        h={**h,'content-length':str(len(body))}
        self.transport.sendto((first+'\r\n'+''.join(k+': '+v+'\r\n' for k,v in h.items())+'\r\n').encode()+body,address)
    def response(self,h,code,reason,extra=None,body=b''):
        fields={k:h[k] for k in ('via','from','to','call-id','cseq')}
        fields['to']=h['to']+';tag=proxy' if ';tag=' not in h['to'] else h['to']
        fields.update(extra or {})
        self.send(f'SIP/2.0 {code} {reason}',fields,body)
    def dial_closer(self,auth=None,cseq=1):
        h={'via':f'SIP/2.0/UDP 127.0.0.1:15061;branch=z9hG4bKcloser{cseq}',
           'from':'<sip:LAB_BOT@127.0.0.1>;tag=proxycloser','to':'<sip:LAB_CLOSER@127.0.0.1>',
           'call-id':'fixture-closer@127.0.0.1','cseq':f'{cseq} INVITE',
           'contact':'<sip:LAB_BOT@127.0.0.1:15061>','content-type':'application/sdp'}
        if auth:h['authorization']=auth
        self.closer=h
        self.send('INVITE sip:LAB_CLOSER@127.0.0.1:15063 SIP/2.0',h,sdp(24110),('127.0.0.1',15063))
    def datagram_received(self,data,address):
        first,h,body=parse(data)
        if address[1]==15062:
            if first.startswith('INVITE'):
                if 'authorization' not in h:
                    self.response(h,401,'Unauthorized',{'www-authenticate':f'Digest realm="fixture",nonce="{self.nonce}",algorithm=MD5,qop="auth"'})
                else:
                    f=digest_fields(h['authorization'])
                    self.authorized=f['response']==digest_response('LAB_PARTICIPANT',SECRET,'INVITE',f['uri'],f)
                    if not self.authorized:return
                    self.caller=h
                    self.response(h,200,'OK',{'contact':'<sip:79791@127.0.0.1:15061>','content-type':'application/sdp'},sdp(24110))
            elif first.startswith('BYE'):
                self.response(h,200,'OK')
                if self.closer:
                    fields=dict(self.closer);fields['cseq']=fields['cseq'].split()[0]+(' BYE' if self.closer_up else ' CANCEL')
                    self.send(('BYE' if self.closer_up else 'CANCEL')+' sip:LAB_CLOSER@127.0.0.1:15063 SIP/2.0',fields,address=('127.0.0.1',15063))
        elif address[1]==15063 and first.startswith('SIP/2.0 401'):
            f=digest_fields(h['www-authenticate']);f.update(username='LAB_CLOSER',uri='sip:LAB_CLOSER@127.0.0.1:15063',nc='00000001',cnonce='c'*16,qop='auth')
            f['response']=digest_response('LAB_CLOSER',SECRET,'INVITE',f['uri'],f)
            self.dial_closer('Digest '+','.join(f'{k}="{v}"' for k,v in f.items()),2)
        elif address[1]==15063 and first.startswith('SIP/2.0 200') and h['cseq'].endswith('INVITE'):
            self.closer_up=True
            fields={**self.closer,'to':h['to'],'cseq':'2 ACK'}
            self.closer=fields
            self.send('ACK sip:LAB_CLOSER@127.0.0.1:15063 SIP/2.0',fields,address=('127.0.0.1',15063))
    def relay(self,data,address):
        if address[1] in (25062,25063):self.rtp.sendto(data,('127.0.0.1',25063 if address[1]==25062 else 25062))


class EndpointFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.proxy=Proxy();loop=asyncio.get_running_loop()
        self.sip,_=await loop.create_datagram_endpoint(lambda:self.proxy,local_addr=('127.0.0.1',15061))
        self.rtp,self.rtp_protocol=await loop.create_datagram_endpoint(lambda:Receiver(self.proxy.relay),local_addr=('127.0.0.1',24110))
        self.proxy.rtp=self.rtp
        self.caller=SyntheticEndpoint('caller',SECRET);self.closer=SyntheticEndpoint('closer',SECRET)
        await self.caller.start();await self.closer.start()
    async def asyncTearDown(self):
        await self.caller.close();await self.closer.close();self.sip.abort();self.rtp.abort()
        await asyncio.wait_for(self.proxy.closed.wait(),2);await asyncio.wait_for(self.rtp_protocol.closed.wait(),2)


class EndpointTests(EndpointFixture):
    async def test_digest_invite_two_way_pcmu_and_bye(self):
        await self.caller.invite_call('d'*64)
        self.assertTrue(self.proxy.authorized)
        self.proxy.dial_closer()
        await asyncio.wait_for(self.closer.connected.wait(),2)
        pcm=struct.pack('<h',1200)*1600
        await self.caller.say(pcm);await self.closer.say(pcm)
        await asyncio.sleep(.1)
        self.assertGreater(self.caller.rx_packets,0);self.assertGreater(self.closer.rx_packets,0)
        self.assertTrue(any(self.caller.received));self.assertTrue(any(self.closer.received))
        self.assertGreaterEqual(self.closer.challenges,1)
        authentication=[row['accepted'] for row in self.closer.sip_evidence if row['event']=='closer_authentication']
        self.assertEqual(authentication,[False,True])
        self.assertNotIn(SECRET,str(self.closer.sip_evidence))
        self.assertNotIn(self.closer.nonce,str(self.closer.sip_evidence))
        await self.caller.hangup();await asyncio.wait_for(self.closer.ended.wait(),2)
    async def test_retained_guard_stop_cancels_ringing_before_answer(self):
        self.closer.answer_delay=10
        await self.caller.invite_call('d'*64)
        self.proxy.dial_closer();await asyncio.wait_for(self.closer.ringing.wait(),2)
        requests=[]
        async def rpc(request):
            requests.append(request)
            return {'return_issued':True,'handoff':'pending'} if request['op']=='guard_status' else {'stop_required':True}
        class FakeSTT:
            def __init__(self,*args):self.bytes=0
            async def connect(self):return True
            async def send_audio(self,data):self.bytes+=len(data)
            async def close(self):pass
        guard=CallerGuard(self.caller,'fixture','d'*64,rpc,factory=FakeSTT)
        await guard.start();await self.caller.say(struct.pack('<h',1000)*1600)
        await guard.result(STTResult(text='I withdraw my consent.',is_final=True,meaningful=True,confidence=.99))
        await asyncio.wait_for(self.closer.ended.wait(),2)
        self.assertFalse(self.closer.connected.is_set());self.assertGreater(guard.client.bytes,0)
        self.assertEqual(requests[-1]['op'],'guard_stop')
        await guard.close()
    async def test_unapproved_sdp_and_source_rejected(self):
        with self.assertRaises(ValueError):media_address(sdp(9999),range(24100,24200))
        with self.assertRaises(ValueError):media_address(sdp(24110).replace(b'127.0.0.1',b'192.0.2.1'),range(24100,24200))
        self.caller.on_sip(b'junk',('192.0.2.1',15061));self.assertEqual(self.caller.rejected,1)


class ModuleDependencyTests(unittest.TestCase):
    def test_installed_symbol_failure_is_detectable_without_ldd_failure(self):
        exported,required=symbols('ast_sockaddr_to_pj_sockaddr U\nast_core_func U\nlocal_export T 123 10\n')
        objects={'res_rtp_asterisk':(exported,required)}
        self.assertEqual(unresolved({'ast_core_func'},objects),{'res_rtp_asterisk':['ast_sockaddr_to_pj_sockaddr']})
        objects['res_pjproject']=({'ast_sockaddr_to_pj_sockaddr'},set())
        self.assertFalse(unresolved({'ast_core_func'},objects))
    def test_explicit_order_and_zero_modules_never_pass(self):
        config=module_configuration()
        self.assertIn('autoload=no',config)
        self.assertLess(config.index('preload=res_sorcery_config.so'),config.index('preload=res_pjproject.so'))
        self.assertLess(config.index('preload=res_pjproject.so'),config.index('load=res_rtp_asterisk.so'))
        self.assertFalse(module_running('0 modules loaded','res_rtp_asterisk'))
        self.assertFalse(module_running('res_rtp_asterisk.so RTP 0 Not Running core','res_rtp_asterisk'))
        self.assertTrue(module_running('res_rtp_asterisk.so RTP 0 Running core','res_rtp_asterisk'))


class StartupEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_zero_module_failure_preserves_role_and_stage(self):
        from scripts.check_sip_lab import check
        with tempfile.TemporaryDirectory() as directory:
            root=(Path(directory)/'private').resolve()
            generate(root,'/usr/lib/x86_64-linux-gnu/asterisk/modules','/usr/bin/python3')
            async def cli(config,operation):
                if operation=='core show version':return 'Asterisk 18.10.0~dfsg+~cs6.10.40431411-2 built fixture\n'
                name=operation.split()[-1]
                return '0 modules loaded' if name=='res_rtp_asterisk.so' else name+' fixture 0 Running core\n'
            report={}
            with patch('scripts.check_sip_lab.command',side_effect=cli):
                with self.assertRaisesRegex(ValueError,'required_private_module_not_running:res_rtp_asterisk'):
                    await check(root,report)
            self.assertEqual(report['failed_stage'],'bot_module_res_rtp_asterisk')
            for role in ('bot','return'):
                self.assertFalse(next(x for x in report['instances'][role]['module_checks'] if x['module']=='res_rtp_asterisk')['running'])


if __name__=='__main__':unittest.main()
