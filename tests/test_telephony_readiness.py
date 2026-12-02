"""Failure-path checks discovered during consolidated local readiness review."""
import asyncio
import unittest
from telephony.config import SimulationConfig
from telephony.capacity import Capacity
from telephony.registry import CallRegistry
from telephony.models import CallIdentity,CallRecord
from telephony.journal import SyntheticJournal
from telephony.call_control import SimulatedCallControl
from telephony.lifecycle import CallLifecycle
from telephony.session import SimulationTransport
from telephony.audiosocket import Frame,encode,ProtocolError
from telephony.playout import VirtualClock
from telephony.simulator import FixtureTTSProvider


class ReadinessFailureTests(unittest.IsolatedAsyncioTestCase):
    def test_invalid_resource_limits_fail_before_allocation(self):
        for fields in ({'max_buffer_ms':float('nan')},{'max_buffer_ms':float('inf')},
                       {'max_buffer_ms':40.5},{'max_sessions':.5},{'max_events':True}):
            with self.subTest(fields=fields),self.assertRaises(ValueError):SimulationConfig(**fields)
    async def asyncSetUp(self):
        self.cfg=SimulationConfig();self.registry=CallRegistry(Capacity(self.cfg))
        self.i=CallIdentity();self.owner=self.registry.expect(self.i);self.record=CallRecord(self.i)
        self.life=CallLifecycle(self.record,SimulatedCallControl(),SyntheticJournal(),self.cfg)
        self.t=SimulationTransport(self.i,self.owner,self.registry,self.life,self.cfg,clock=VirtualClock())
    async def asyncTearDown(self):
        await self.t.close();self.registry.release(self.i.internal_id,self.owner)
    async def test_duplicate_audio_end_acknowledges_only_once(self):
        data,_=await FixtureTTSProvider().synthesize('synthetic')
        await self.t.send_encoded_audio(data,content_type='audio/wav',provider='synthetic_fixture',voice='SIM_TONE',generation_id=0)
        event={'type':'ctrl','action':'audio_end','generation_id':0}
        await self.t.send_event(event);await self.t.send_event(event)
        async with asyncio.timeout(2):
            while self.t.drain_tasks:await asyncio.sleep(.005)
        self.assertEqual(self.t.playout.completed,1)
        inputs=[]
        while not self.t.incoming.empty():inputs.append(await self.t.receive())
        self.assertEqual(sum(m.kind=='playout_complete' for m in inputs),1)
    async def test_truncated_eof_is_technical_failure_and_disconnect(self):
        await self.t.feed_media(encode(Frame(1,self.i.media_id.bytes)))
        await self.t.feed_media(b'\x10\x01')
        with self.assertRaises(ProtocolError):await self.t.media_eof()
        self.assertTrue(self.record.technical_failure)
        self.assertEqual((await self.t.receive()).kind,'disconnect')
