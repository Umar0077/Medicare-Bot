import asyncio
import unittest
from uuid import uuid4
from telephony.playout import Playout,VirtualClock
from telephony.capacity import Capacity
from telephony.config import SimulationConfig
from telephony.ami import AMIParser,AMIObserver,AMIError,FakeAMIServer
from telephony.registry import CallRegistry
from telephony.models import CallIdentity


class PlayoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_late_scheduler_never_catches_up_in_bursts(self):
        class LateClock(VirtualClock):
            async def sleep(self,seconds): await super().sleep(seconds+.03)
        cfg=SimulationConfig();budget=Capacity(cfg);sent=[]
        async def sink(gen,data,when):sent.append(when)
        p=Playout(cfg,budget,sink,LateClock());p.cancel(1)
        for _ in range(5):await p.enqueue(1,bytes(320))
        await p.drain(1);await p.close()
        self.assertEqual(len(sent),5)
        self.assertTrue(all(b-a>=.04999 for a,b in zip(sent,sent[1:])))
        self.assertEqual(budget.queued,0)
    async def test_pacing_and_drain_are_not_audibility(self):
        cfg=SimulationConfig(max_buffer_ms=60);budget=Capacity(cfg);sent=[]
        async def sink(gen,data,when):sent.append(when)
        p=Playout(cfg,budget,sink,VirtualClock());p.cancel(1)
        for _ in range(12):await p.enqueue(1,bytes(320))
        self.assertTrue(await p.drain(1));self.assertEqual(p.dispatched,12)
        self.assertTrue(all(b-a>=.019999 for a,b in zip(sent,sent[1:])))
        self.assertLessEqual(p.max_depth,3);await p.close();self.assertEqual(budget.queued,0)
    async def test_cancellation_during_scheduled_wait_drops_old_audio(self):
        gate=asyncio.Event()
        class Clock(VirtualClock):
            async def sleep(self,seconds):await gate.wait();await super().sleep(seconds)
        cfg=SimulationConfig();budget=Capacity(cfg);sent=[]
        async def sink(*args):sent.append(args)
        p=Playout(cfg,budget,sink,Clock());p.cancel(1);await p.enqueue(1,bytes(320));await asyncio.sleep(0)
        p.cancel(2);gate.set();await asyncio.sleep(.01)
        self.assertFalse(sent);self.assertFalse(await p.drain(1));await p.close();self.assertEqual(budget.queued,0)
    async def test_dispatch_failure_and_cleanup(self):
        async def bad(*args):raise OSError('synthetic')
        cfg=SimulationConfig();c=Capacity(cfg);p=Playout(cfg,c,bad,VirtualClock());p.cancel(1)
        await p.enqueue(1,bytes(320));await asyncio.sleep(.01)
        with self.assertRaises(RuntimeError):await p.drain(1)
        await p.close();self.assertEqual(c.queued,0)


class AMITests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_multiple_and_repeated_fields(self):
        data=b'Event: VarSet\r\nVariable: A=one\r\nVariable: B=two\r\n\r\nEvent: Hangup\r\nUniqueid: SIM_CH\r\n\r\n'
        for size in (1,7,4096):
            parser=AMIParser();server=FakeAMIServer([data[i:i+size] for i in range(0,len(data),size)])
            result=[m async for m in server.events(parser)]
            self.assertEqual(result[0]['Variable'],['A=one','B=two']);self.assertEqual(len(result),2)
    def test_malformed_bounded_and_truncated(self):
        for data in (b'invalid\r\n\r\n',b'Event: '+b'x'*9000):
            with self.assertRaises(AMIError):AMIParser().feed(data)
        p=AMIParser();p.feed(b'Event: incomplete')
        with self.assertRaises(AMIError):p.eof()
    def test_observation_categories_and_correlation(self):
        registry=CallRegistry(Capacity(SimulationConfig()));i=CallIdentity();owner=registry.expect(i)
        o=AMIObserver(registry)
        for name in o.kinds:
            message={'Event':[name],'EventID':[str(uuid4())],'PBX':[i.pbx],'Uniqueid':[i.channel],
                     'Linkedid':[i.linked],'Timestamp':['1'],'ChannelStateDesc':['Up']}
            event=o.normalize(message);self.assertEqual(event.call_id,i.internal_id)
            self.assertNotEqual(event.kind,'handoff_complete')
        message['Uniqueid']=['SIM_WRONG']
        with self.assertRaises(ValueError):o.normalize(message)
        registry.add_channel(i.internal_id,owner,'SIM_ALIAS');message['Uniqueid']=['SIM_ALIAS']
        self.assertEqual(o.normalize(message).channel,i.channel)
    def test_no_action_capability(self):
        self.assertFalse(hasattr(FakeAMIServer([]),'send'));self.assertFalse(hasattr(AMIObserver(None),'originate'))
