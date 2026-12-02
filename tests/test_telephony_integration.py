import asyncio
import io
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4
from telephony.config import SimulationConfig
from telephony.models import CallIdentity,CallRecord,CallState,Handoff
from telephony.capacity import Capacity,CapacityExceeded
from telephony.registry import CallRegistry
from telephony.journal import SyntheticJournal
from telephony.call_control import SimulatedCallControl,HangupRequest
from telephony.lifecycle import CallLifecycle,cleanup_resources
from telephony.session import SimulationTransport
from telephony.simulator import run_simulation,run_one,services_for
from telephony.playout import VirtualClock
from telephony.audiosocket import Frame,encode,ProtocolError
from telephony.audio import AudioError
from telephony.monitoring import TelephonyMetrics,redact
from voicebot.session import ConversationSession


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_refusal_prevents_handoff(self):
        result=await run_simulation(1,'refusal')
        call=result['results'][0]
        self.assertEqual(call['handoff'],'not_requested')
        self.assertNotEqual(call['conversation_outcome'],'TRANSFER_READY')
        self.assertEqual(call['cleanup'],'completed')
    async def test_bot_first_optout_and_native_handoff_simulation(self):
        for scenario in ('optout','handoff'):
            result=await run_simulation(1,scenario)
            call=result['results'][0]
            self.assertEqual(call['handoff'],'verified' if scenario=='handoff' else 'not_requested')
            self.assertEqual(call['cleanup'],'completed');self.assertFalse(call['caller_audibility_verified'])
            self.assertEqual(result['capacity_after_cleanup']['active'],0)
    async def test_user_first_shared_core(self):
        cfg=SimulationConfig();registry=CallRegistry(Capacity(cfg))
        call=await run_one(cfg,registry,bot_first=False)
        self.assertEqual(call['conversation_outcome'],'DO_NOT_CALL');self.assertGreater(call['output_frames'],0)
    async def test_concurrent_1_5_10_and_no_external_connectivity(self):
        with patch('socket.socket.connect',side_effect=AssertionError('network forbidden')):
            for count in (1,5,10):
                result=await run_simulation(count)
                self.assertEqual(len({c['session_id'] for c in result['results']}),count)
                self.assertTrue(all(c['cleanup']=='completed' for c in result['results']))
                self.assertEqual(result['capacity_after_cleanup'],dict(active=0,pending=0,providers=0,queued=0))


class TransportSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_handshake_deadline(self):
        self.t.config=replace(self.cfg,initialization_timeout=.01)
        with self.assertRaises(TimeoutError): await self.t.open()
    async def test_empty_synthesis_cannot_ack_delivery(self):
        await self.t.send_event({'type':'ctrl','action':'audio_end','generation_id':0})
        self.assertTrue(self.r.technical_failure)
        self.assertEqual(self.t.playout.completed,0)
    async def test_actual_core_session_identity_matches_call(self):
        services,clients=services_for(self.t)
        await self.t.feed_media(encode(Frame(1,self.i.media_id.bytes)))
        self.task=asyncio.create_task(ConversationSession(services).run(self.t,'synthetic',session_id=str(self.i.conversation_id)))
        async with asyncio.timeout(5):
            while not any(e.get('type')=='state' for e in self.t.events): await asyncio.sleep(.01)
        states=[e for e in self.t.events if e.get('type')=='state']
        self.assertTrue(all(e['session_id']==str(self.i.conversation_id) for e in states))
        self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
        await services.tts_manager.close()
    async def asyncSetUp(self):
        self.cfg=SimulationConfig();self.registry=CallRegistry(Capacity(self.cfg));self.i=CallIdentity()
        self.owner=self.registry.expect(self.i);self.r=CallRecord(self.i);self.control=SimulatedCallControl()
        self.l=CallLifecycle(self.r,self.control,SyntheticJournal(),self.cfg)
        self.t=SimulationTransport(self.i,self.owner,self.registry,self.l,self.cfg,clock=VirtualClock())
        self.task=None
    async def asyncTearDown(self):
        if self.task:self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
        await self.t.close();self.registry.release(self.i.internal_id,self.owner)
    async def test_unmatched_uuid_is_rejected(self):
        with self.assertRaises(ProtocolError):await self.t.feed_media(encode(Frame(1,uuid4().bytes)))
        self.assertTrue(self.r.technical_failure);self.assertFalse(self.t.handshake.is_set())
    async def test_tts_chime_is_explicit_failure_not_delivery(self):
        with self.assertRaises(AudioError):
            await self.t.send_encoded_audio(b'bad',content_type='audio/wav',provider='local_fallback',voice='local_chime',generation_id=0)
        self.assertTrue(self.r.technical_failure);self.assertEqual(self.t.output_frames,0)
        await self.t.send_event({'type':'meta','signal':'[TRANSFER]','final_outcome':'TRANSFER_READY'})
        self.assertEqual(self.r.conversation_outcome,'TECHNICAL_ERROR');self.assertFalse(self.control.requests)
    async def test_ambiguous_and_failed_transcripts_never_confirm(self):
        for kw in ({'ambiguous':True},{'failed':True},{'confidence':.1}):
            self.assertFalse(await self.t.submit_transcript('Yes',**kw))
        self.assertTrue(self.t.incoming.empty());self.assertFalse(self.r.consent)
    async def test_withdrawal_during_announcement_cancels_audio(self):
        await self.l.prepare();await self.l.ready()
        self.t.playout.cancel(1);await self.t.playout.enqueue(1,bytes(320))
        await self.t.submit_transcript('Do not call me again')
        self.assertTrue(self.r.dnc);self.assertTrue(self.t.playout.queue.empty())
        msg=await self.t.receive();self.assertEqual(msg.kind,'transcript')
        await self.t.send_event({'type':'meta','signal':'[TRANSFER]','final_outcome':'TRANSFER_READY'})
        self.assertFalse(self.control.requests);self.assertEqual(self.r.conversation_outcome,'DO_NOT_CALL')
    async def test_media_close_does_not_erase_call_registry(self):
        await self.t.feed_media(encode(Frame(1,self.i.media_id.bytes)))
        await self.t.open();await self.t.close()
        self.assertIn(self.i.internal_id,self.registry.entries)
        self.assertEqual(self.registry.capacity.snapshot()['providers'],0)
        self.assertIsNone(self.r.termination)
    async def test_neutral_readiness_and_playout_inputs(self):
        await self.t.feed_media(encode(Frame(1,self.i.media_id.bytes)));await self.t.open()
        messages=[await self.t.receive() for _ in range(4)]
        self.assertEqual([m.kind for m in messages],['command','command','media_ready','audio'])
        self.assertTrue(messages[2].input_ready);self.assertNotIn('browser',repr(messages))
    async def test_provider_callback_stop_bypasses_announcement_gate(self):
        services,clients=services_for(self.t)
        client=services.create_stt('synthetic',services.get_campaign().stt,on_result=lambda _:None,on_error=lambda _:None)
        await self.l.prepare();await self.l.ready();await client.emit('Do not call me again')
        self.assertTrue(self.r.dnc)
        await services.tts_manager.close()
    async def test_simulated_hangup_ack_not_observed_disconnect(self):
        await self.control.request_hangup(HangupRequest(self.i.internal_id,uuid4()))
        self.assertIsNone(self.r.termination)
    def test_liveness_readiness_and_redaction(self):
        m=TelephonyMetrics();self.assertFalse(m.readiness()['simulation_ready']);self.assertFalse(m.readiness(media=True,providers=True,models=True)['external_ready'])
        text=redact('password=secret123 token=abc api_key=xyz +1 202 555 0100')
        self.assertNotIn('secret123',text);self.assertNotIn('abc',text);self.assertNotIn('xyz',text);self.assertNotIn('555',text)
