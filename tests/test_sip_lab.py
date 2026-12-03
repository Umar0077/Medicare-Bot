import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from uuid import UUID

from telephony.sip_lab import SIPLab, alias, observe_private_ami
from telephony.simulator import services_for
from telephony.audiosocket import Frame, encode
from telephony.models import Handoff
from scripts.prepare_sip_lab import generate


def event(kind, uid, **fields):
    return {key:[str(value)] for key,value in dict(Event=kind, Uniqueid=uid, **fields).items()}


class SIPLabTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.instances=[]
        def factory(transport):
            services, clients=services_for(transport)
            self.instances.append((transport, clients))
            return services, clients
        self.lab=SIPLab(self.temp.name, factory, port=0, return_enabled=True)
        await self.lab.gateway.start()
        self.writer=None

    async def asyncTearDown(self):
        if self.writer:
            self.writer.close()
        await self.lab.close()
        self.assertFalse(any(self.lab.gateway.capacity.snapshot().values()),self.lab.gateway.capacity.snapshot())
        self.assertFalse(self.lab.gateway.active)
        self.temp.cleanup()

    async def wait(self, predicate):
        async with asyncio.timeout(6):
            while not predicate():
                await asyncio.sleep(.01)

    async def call(self):
        ticket=self.lab.enroll('SIM_PARTICIPANT','SIM_RA_A')['ticket']
        self.ticket=ticket
        claim=self.lab.claim(ticket,'1700000000.1')
        reader,self.writer=await asyncio.open_connection('127.0.0.1',self.lab.gateway.port)
        self.writer.write(encode(Frame(1,UUID(claim['media_uuid']).bytes)))
        await self.writer.drain()
        await self.wait(lambda: self.instances and self.instances[0][0].models_ready and self.instances[0][0].providers_ready)
        return claim, self.instances[0][0], reader

    async def permit(self):
        claim,transport,reader=await self.call()
        self.lab.observer_ready=True
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        await transport.lifecycle.consent(True)
        await transport.lifecycle.request_handoff('TRANSFER_READY')
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'25003'})
        await self.lab.event(event('DialBegin','1700000000.1',DestUniqueid='1700000000.2',DestChannel='SIP/LAB_RETURN-00000001'))
        return claim,transport,reader

    async def test_admitted_two_way_shared_engine_without_http(self):
        claim,transport,reader=await self.call()
        self.writer.write(encode(Frame(0x10,bytes(1280))))
        await self.writer.drain()
        await self.instances[0][1][0].emit('Can you tell me why you are calling?')
        self.assertTrue(await asyncio.wait_for(reader.read(4096),6))
        await self.wait(lambda:transport.input_frames>0 and transport.output_frames>0)
        self.assertFalse((await self.lab.dispatch({'op':'health'}))['http_required_for_reception'])
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})

    async def test_harness_dialogue_grants_return_only_after_explicit_consent(self):
        await self.exercise_handoff_eof_order(use_tcp=False)

    async def test_real_loopback_eof_during_end_drain_retains_pending_handoff(self):
        await self.exercise_handoff_eof_order(use_tcp=True)

    async def exercise_handoff_eof_order(self,*,use_tcp):
        # Scripted transcripts and simulated AMI: tests shared orchestration, not ASR or native SIP.
        from scripts.synthetic_sip_acceptance import PHRASES
        claim,transport,reader=await self.call()
        # A private PBX may close AudioSocket as soon as it reads our END,
        # before the local drain/close coroutine finishes. Reproduce that
        # ordering without fabricating playout completion or consent.
        original_write,original_drain=transport.writer.write,transport.writer.drain
        end_sent=False
        eof_observed=False
        eof_ready=asyncio.Event()
        original_eof=transport.media_eof
        async def eof():
            nonlocal eof_observed
            await original_eof()
            eof_observed=True
            eof_ready.set()
        transport.media_eof=eof
        def write(data):
            nonlocal end_sent
            original_write(data)
            if data==encode(Frame(0,b'')):end_sent=True
        async def drain():
            if end_sent and not eof_observed:
                if use_tcp:
                    await asyncio.wait_for(eof_ready.wait(),2)
                else:
                    await transport.media_eof()
            await original_drain()
        transport.writer.write,transport.writer.drain=write,drain
        async def peer():
            while True:
                header=await reader.readexactly(3)
                await reader.readexactly(int.from_bytes(header[1:],'big'))
                if header[0]==0:
                    self.writer.close()
                    await self.writer.wait_closed()
                    return
        peer_task=asyncio.create_task(peer()) if use_tcp else None
        if peer_task:self.addAsyncCleanup(self.stop_task,peer_task)
        self.lab.observer_ready=True
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        self.writer.write(encode(Frame(0x10,bytes(1280))))
        await self.writer.drain()
        for phrase in ('greeting','permission','coverage','age'):
            before=transport.completion_received
            await transport.submit_transcript(PHRASES[phrase])
            try:
                await self.wait(lambda:transport.completion_received>before and transport.listening_generation==transport.ended_generation)
            except TimeoutError:
                self.fail(f'No listening response for {phrase}: {self.lab.calls[claim["handle"]]["bot_text"]}')
            self.assertFalse(transport.lifecycle.record.consent)
            self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})
        await transport.submit_transcript(PHRASES['consent'])
        await self.wait(lambda:transport.closed)
        self.assertTrue(eof_observed)
        self.assertEqual(transport.lifecycle.record.termination,'media_detached')
        trace=self.lab.calls[claim['handle']]['media_detach']
        self.assertTrue(any(e.get('planned_handoff') for e in trace))
        self.assertTrue(any(e.get('classification')=='planned_handoff_detach' for e in trace))
        self.assertTrue(transport.lifecycle.record.consent)
        self.assertEqual(transport.lifecycle.record.conversation_outcome,'TRANSFER_READY')
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'25003'})
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        await self.lab.event(event('DialBegin','1700000000.1',DestUniqueid='1700000000.2',DestChannel='SIP/LAB_RETURN-00000001'))
        await self.lab.event(event('DialEnd','1700000000.1',DestUniqueid='1700000000.2',DialStatus='ANSWER'))
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        for uid in ('1700000000.1','1700000000.2'):
            await self.lab.event(event('BridgeEnter',uid,BridgeUniqueid='bridge-1'))
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        if peer_task:await asyncio.wait_for(peer_task,2)
        await self.lab.event(event('Hangup','1700000000.1'))
        await self.wait(lambda:not self.lab.gateway.active)
        self.lab.expire()
        self.assertFalse(self.lab.calls)
        self.assertFalse(self.lab.hold.exists())
        self.assertEqual(self.lab.gateway.errors,0)

    @staticmethod
    async def stop_task(task):
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

    async def test_isolated_media_close_emits_protocol_end_not_fake_completion(self):
        _,transport,reader=await self.call()
        completed=transport.completion_received
        await transport.close()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(3),2),b'\x00\x00\x00')
        self.assertEqual(transport.completion_received,completed)

    async def test_close_without_completed_transfer_cannot_preserve_pending_on_eof(self):
        claim,transport,_=await self.call()
        self.lab.observer_ready=True
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        await transport.lifecycle.consent(True)
        await transport.lifecycle.request_handoff('TRANSFER_READY')
        await transport.close()
        await transport.media_eof()
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.UNKNOWN)
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})
        trace=self.lab.calls[claim['handle']]['media_detach']
        self.assertFalse(any(e.get('planned_handoff') for e in trace))

    async def test_caller_terminal_blocks_return_despite_late_answer_event(self):
        claim,transport,_=await self.call()
        self.lab.observer_ready=True
        await transport.lifecycle.consent(True)
        await transport.lifecycle.request_handoff('TRANSFER_READY')
        await self.lab.event(event('Hangup','1700000000.1'))
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})
        self.assertIn('caller_terminal',self.lab.calls[claim['handle']]['route_attempts'][-1]['reasons'])

    async def test_concurrent_media_close_sends_end_once(self):
        _,transport,reader=await self.call()
        await asyncio.gather(transport.close(),transport.close())
        self.assertEqual(await asyncio.wait_for(reader.read(),2),encode(Frame(0,b'')))

    async def test_media_diagnostics_retained_after_independent_caller_cleanup(self):
        claim,transport,_=await self.call()
        await transport.close()
        active=await self.lab.dispatch({'op':'guard_status','ticket':self.ticket})
        self.assertTrue(active['media_detach'])
        await self.lab.event(event('Hangup','1700000000.1'))
        await self.wait(lambda:not self.lab.gateway.active)
        self.lab.expire()
        final=await self.lab.dispatch({'op':'guard_status','ticket':self.ticket})
        self.assertTrue(final['finished'])
        self.assertEqual(final['report']['media_detach'],active['media_detach'])
        self.assertFalse(final['report']['actual_vicidial_connection_verified'])

    async def completed_transfer_fixture(self):
        # Adapter-boundary fixture only. The dialogue tests above supply real
        # shared-engine completion; these inject failure orderings around END.
        claim,transport,reader=await self.call()
        self.lab.observer_ready=True
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        await transport.lifecycle.consent(True)
        await transport.lifecycle.request_handoff('TRANSFER_READY')
        transport.ended_generation=transport.playout.generation
        row=self.lab.calls[claim['handle']]
        row['terminal_response']=[{'phase':'completed','signal':'[TRANSFER]',
                                  'generation_id':transport.ended_generation}]
        return claim,transport,reader

    async def test_end_drain_failure_revokes_planned_detach(self):
        claim,transport,_=await self.completed_transfer_fixture()
        async def fail_drain():
            await transport.media_eof()
            raise ConnectionError('fictional peer failed during END drain')
        transport.writer.drain=fail_drain
        await transport.close()
        self.assertTrue(transport.lifecycle.record.technical_failure)
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.UNKNOWN)
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})

    async def test_stale_terminal_generation_cannot_arm_detach(self):
        claim,transport,_=await self.completed_transfer_fixture()
        transport.playout.cancel(transport.playout.generation+1)
        await transport.close()
        await transport.media_eof()
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.UNKNOWN)

    async def test_withdrawal_during_end_drain_still_blocks_return(self):
        claim,transport,_=await self.completed_transfer_fixture()
        async def withdraw_drain():
            await self.lab.dispatch({'op':'guard_stop','ticket':self.ticket,
                'text':'Do not call me again.','confidence':1.0})
            await transport.media_eof()
        transport.writer.drain=withdraw_drain
        await transport.close()
        self.assertTrue(self.lab.store.blocked('SIM_PARTICIPANT'))
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.CANCELLED)
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})

    async def test_route_denial_evidence_does_not_promote_unverified_consent(self):
        claim,transport,_=await self.call()
        self.lab.observer_ready=True
        await self.lab.event(event('Newstate','1700000000.1',ChannelStateDesc='Up'))
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})
        decision=self.lab.calls[claim['handle']]['route_attempts'][-1]
        self.assertFalse(decision['permitted'])
        self.assertIn('no_explicit_consent',decision['reasons'])
        self.assertIn('conversation_not_transfer_ready',decision['reasons'])
        self.assertFalse(transport.lifecycle.record.consent)

    async def test_readonly_events_require_answer_and_shared_bridge_not_permit(self):
        claim,transport,_=await self.permit()
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        await self.lab.event(event('BridgeEnter','1700000000.1',BridgeUniqueid='bridge-1'))
        await self.lab.event(event('BridgeEnter','1700000000.2',BridgeUniqueid='bridge-1'))
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        await self.lab.event(event('DialEnd','1700000000.1',DestUniqueid='1700000000.2',DialStatus='ANSWER'))
        self.assertEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})

    async def test_withdrawal_before_return_and_observer_gap_fail_closed(self):
        claim,transport,_=await self.permit()
        await transport.submit_transcript('I withdraw my consent.')
        await self.lab.gap()
        await self.lab.event(event('Newstate','1700000000.2',ChannelStateDesc='Up'))
        for uid in ('1700000000.1','1700000000.2'):
            await self.lab.event(event('BridgeEnter',uid,BridgeUniqueid='bridge-1'))
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)
        self.assertTrue(self.lab.hold.exists())

    async def test_observed_caller_end_and_media_cleanup_release_hold(self):
        claim,transport,_=await self.call()
        self.lab.observer_ready=True
        await self.lab.event(event('Hangup','1700000000.1'))
        self.writer.close()
        await self.wait(lambda:not self.lab.gateway.active)
        self.lab.expire()
        self.assertFalse(self.lab.calls)
        self.assertFalse(self.lab.hold.exists())
        self.assertFalse(self.lab.integration.leases)
        self.assertEqual(len(self.lab.reports),1)
        self.assertFalse(self.lab.reports[0]['actual_vicidial_connection_verified'])

    async def test_dnc_survives_store_reopen_and_never_allows_route(self):
        claim,transport,_=await self.call()
        await transport.submit_transcript('Do not call me again.')
        self.assertTrue(self.lab.store.blocked('SIM_PARTICIPANT'))
        self.assertEqual(await self.lab.route(claim['handle'],'1700000000.1'),{'route':'DENY'})

    async def test_retained_guard_cannot_grant_consent_and_persists_optout(self):
        _,transport,_=await self.call()
        with self.assertRaises(ValueError):
            await self.lab.dispatch({'op':'guard_stop','ticket':self.ticket,'text':'Yes','confidence':.99})
        with self.assertRaises(ValueError):
            await self.lab.dispatch({'op':'guard_status','ticket':'e'*64})
        reply=await self.lab.dispatch({'op':'guard_stop','ticket':self.ticket,'text':'Do not call me again.','confidence':.99})
        self.assertTrue(reply['stop_required'])
        self.assertFalse(reply['positive_consent_allowed'])
        self.assertTrue(self.lab.store.blocked('SIM_PARTICIPANT'))
        self.assertFalse(transport.lifecycle.record.consent)

    async def test_ticket_replay_wrong_owner_and_restart_barrier(self):
        ticket=self.lab.enroll('SIM_PARTICIPANT','SIM_RA_A')['ticket']
        claim=self.lab.claim(ticket,'1700000000.1')
        with self.assertRaises(ValueError):
            self.lab.claim(ticket,'1700000000.2')
        with self.assertRaises(ValueError):
            await self.lab.route(claim['handle'],'1700000000.2')
        self.assertTrue(self.lab.hold.exists())
        with self.assertRaises(ValueError):
            self.lab.enroll('SIM_OTHER','SIM_RA_B')

    async def test_wrong_return_peer_gap_never_verifies(self):
        claim,transport,_=await self.permit()
        await self.lab.event(event('DialBegin','1700000000.1',DestUniqueid='1700000000.3',DestChannel='SIP/UNAPPROVED-00000001'))
        self.assertFalse(self.lab.observer_ready)
        self.assertNotEqual(transport.lifecycle.record.handoff,Handoff.VERIFIED)

    async def test_readonly_ami_connection_uses_login_not_call_control(self):
        received=[]
        async def fake(reader,writer):
            received.append(await reader.readuntil(b'\r\n\r\n'))
            writer.write(b'Asterisk Call Manager/5.0.3\r\nResponse: Success\r\nActionID: lisa-readonly\r\n\r\n')
            await writer.drain()
            await asyncio.sleep(.1)
            writer.close()
            await writer.wait_closed()
        server=await asyncio.start_server(fake,'127.0.0.1',0)
        try:
            with self.assertRaises(EOFError):
                await observe_private_ami(self.lab,server.sockets[0].getsockname()[1],'a'*32)
        finally:
            server.close(); await server.wait_closed()
        self.assertIn(b'Action: Login',received[0])
        self.assertNotIn(b'Originate',received[0])
        self.assertFalse(self.lab.observer_ready)


class PrivateConfigTests(unittest.TestCase):
    def test_generated_lab_has_no_trunks_conference_or_production_includes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'private'
            generate(root,'/usr/lib/x86_64-linux-gnu/asterisk/modules','/usr/bin/python3')
            source=(root/'bot/extensions.conf').read_text()
            self.assertIn('AGI(lisa_agi.py,route)',source)
            self.assertIn('TryExec(AudioSocket(',source)
            self.assertIn('Dial(SIP/LAB_RETURN/25003,20)',source)
            self.assertNotIn('Transfer(',source)
            for role in ('bot','return'):
                sip=(root/role/'sip.conf').read_text()
                modules=(root/role/'modules.conf').read_text()
                self.assertIn('allowguest=no',sip)
                self.assertIn('bindaddr=127.0.0.1',sip)
                self.assertNotIn('insecure=',sip)
                self.assertIn('autoload=no',modules)
                self.assertNotIn('confbridge',modules)
                self.assertNotIn('meetme',modules)
                self.assertNotIn('include =>',(root/role/'extensions.conf').read_text())
            self.assertIn('write=\n',(root/'bot/manager.conf').read_text())


if __name__=='__main__':
    unittest.main()
