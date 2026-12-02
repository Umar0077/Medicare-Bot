import asyncio
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from telephony.target import TARGET,TargetEnvironment,SIMULATED_AGENT_ROSTER
from telephony.config import SimulationConfig
from telephony.capacity import Capacity,CapacityExceeded
from telephony.registry import CallRegistry,CorrelationError
from telephony.models import CallIdentity,CallRecord,Handoff
from telephony.vicidial import RemoteAgentIntent,SimulatedRemoteAgentControl
from telephony.call_control import HandoffRequest,HangupRequest,SimulatedDispositionRecorder
from telephony.ami import AMIObserver


class AgentInventoryTests(unittest.TestCase):
    def registry(self,available=(),**limits):
        return CallRegistry(Capacity(SimulationConfig(**limits)),agent_roster=SIMULATED_AGENT_ROSTER,available_agents=available)

    def test_confirmed_inventory_is_not_available_capacity(self):
        self.assertEqual(TARGET.remote_agent_count,TARGET.remote_agent_last-TARGET.remote_agent_first+1)
        self.assertEqual(len(SIMULATED_AGENT_ROSTER),49)
        self.assertEqual(TARGET.closer_extension,'25003')
        self.assertEqual(TARGET.bot_extension,'79791')
        with self.assertRaises(ValueError):TargetEnvironment(closer_extension='25002')
        with self.assertRaises(CorrelationError):self.registry().allocate(CallIdentity())

    def test_exclusive_allocation_and_stale_owner_after_reuse(self):
        r=self.registry(SIMULATED_AGENT_ROSTER[:1]);i,t=r.allocate(CallIdentity())
        with self.assertRaises(CorrelationError):r.allocate(CallIdentity())
        with self.assertRaises(CorrelationError):r.release(i.internal_id,uuid4())
        r.release(i.internal_id,t);j,u=r.allocate(CallIdentity())
        r.release(i.internal_id,t)
        self.assertIn(j.internal_id,r.entries);self.assertEqual(i.agent,j.agent)
        r.release(j.internal_id,u)

    def test_disabled_busy_agent_not_reenabled_by_cleanup(self):
        r=self.registry(SIMULATED_AGENT_ROSTER[:1]);i,t=r.allocate(CallIdentity())
        r.set_available(i.agent,False);r.release(i.internal_id,t)
        with self.assertRaises(CorrelationError):r.allocate(CallIdentity())
        r.set_available(i.agent,True);self.assertEqual(r.allocate(CallIdentity())[0].agent,i.agent)

    def test_threaded_collision_prevention(self):
        r=self.registry(SIMULATED_AGENT_ROSTER[:1])
        def reserve(_):
            try:return r.allocate(CallIdentity())
            except CorrelationError:return None
        with ThreadPoolExecutor(8) as pool:results=list(pool.map(reserve,range(20)))
        winners=[x for x in results if x]
        self.assertEqual(len(winners),1);r.release(winners[0][0].internal_id,winners[0][1])
        self.assertEqual(r.capacity.snapshot()['pending'],0)

    def test_failed_admission_and_expiry_release_agent(self):
        r=self.registry(SIMULATED_AGENT_ROSTER[:2],max_sessions=1)
        a,ta=r.allocate(CallIdentity());b,tb=r.allocate(CallIdentity());r.connect(a.media_id,ta)
        with self.assertRaises(CapacityExceeded):r.connect(b.media_id,tb)
        c,tc=r.allocate(CallIdentity());self.assertEqual(c.agent,b.agent)
        r.clock=lambda:1e20;r.expire();self.assertFalse(r.entries)
        self.assertEqual(r.capacity.snapshot(),dict(active=0,pending=0,providers=0,queued=0))

    def test_direct_agent_collision_rejected(self):
        r=CallRegistry(Capacity(SimulationConfig()));a=CallIdentity();r.expect(a)
        with self.assertRaises(CorrelationError):r.expect(replace(CallIdentity(),agent=a.agent))

    def test_target_media_profile_does_not_claim_newer_rates(self):
        with self.assertRaises(ValueError):SimulationConfig(sample_rate=16000)
        self.assertEqual(SimulationConfig(sample_rate=16000,media_profile='generic_simulation').sample_rate,16000)
        self.assertFalse(SimulationConfig.from_env({}).external_enabled)


class RemoteContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_setup_failure_releases_allocated_agent(self):
        from telephony.simulator import run_one
        r=CallRegistry(Capacity(SimulationConfig()),agent_roster=SIMULATED_AGENT_ROSTER,available_agents=SIMULATED_AGENT_ROSTER[:1])
        with patch('telephony.simulator.services_for',side_effect=RuntimeError('synthetic_setup_failure')):
            with self.assertRaises(RuntimeError):await run_one(SimulationConfig(),r)
        self.assertFalse(r.entries);self.assertEqual(r.capacity.snapshot()['pending'],0)
        self.assertEqual(r.allocate(CallIdentity())[0].agent,SIMULATED_AGENT_ROSTER[0])

    async def test_generic_media_profile_is_separate_from_target(self):
        from telephony.simulator import run_simulation
        result=await run_simulation(config=SimulationConfig(sample_rate=16000,media_profile='generic_simulation'))
        self.assertIn('16000',result['results'][0]['media_format'])
        self.assertEqual(result['capacity_after_cleanup'],dict(active=0,pending=0,providers=0,queued=0))
    def setUp(self):
        self.f=json.loads((Path(__file__).parent/'fixtures/remote_agent_contract.json').read_text())
        self.r=CallRegistry(Capacity(SimulationConfig()))
        self.i=CallIdentity(agent='SIM_RA_01',native_call='SIM_CALL_FIXTURE');self.token=self.r.expect(self.i)
        self.c=SimulatedRemoteAgentControl(self.i,self.r)

    def test_status_default_and_val_are_distinct(self):
        fields=dict(self.f['transfer']);fields.pop('status')
        self.assertEqual(RemoteAgentIntent.from_fixture(fields).status,'RAXFER')
        with self.assertRaises(ValueError):RemoteAgentIntent.from_fixture(self.f['undocumented'])
        fields['value']='RAXFER'
        with self.assertRaises(ValueError):RemoteAgentIntent.from_fixture(fields)

    def test_identity_route_and_status_validation(self):
        for change in ({'phone_number':'25003'},{'phone_number':'25002'},{'status':'TOOLONG'},{'agent_user':'15051'}):
            with self.assertRaises(ValueError):RemoteAgentIntent.from_fixture({**self.f['transfer'],**change})
        intent=RemoteAgentIntent.from_fixture({**self.f['transfer'],'agent_user':'SIM_OTHER'})
        with self.assertRaises(ValueError):intent.correlate(self.r,self.i.pbx)

    async def test_native_ack_and_hangup_are_not_observed_outcomes(self):
        record=CallRecord(self.i)
        request=HandoffRequest(self.i.internal_id,uuid4(),1)
        self.assertEqual(await self.c.request_handoff(request),'accepted')
        self.assertEqual(record.handoff,Handoff.NONE)
        self.assertEqual(await self.c.request_hangup(HangupRequest(self.i.internal_id,uuid4())),'acknowledged')
        self.assertIsNone(record.termination)
        self.r.release(self.i.internal_id,self.token)
        with self.assertRaises(ValueError):await self.c.request_handoff(request)

    async def test_disposition_remains_separate_and_conflicts_rejected(self):
        intent=RemoteAgentIntent.from_fixture(self.f['hangup']);self.assertEqual(intent.status,'SIMEND')
        record=CallRecord(self.i);d=SimulatedDispositionRecorder()
        await d.synchronize(record);await d.synchronize(record)
        record.dnc=True
        with self.assertRaises(ValueError):await d.synchronize(record)
        self.assertTrue(record.dnc);self.assertIsNone(record.termination)

    def test_auxiliary_leg_hangup_and_ringing_are_not_caller_end_or_answer(self):
        self.r.add_channel(self.i.internal_id,self.token,'SIM_BOT_LEG')
        fields={'Event':['Hangup'],'PBX':[self.i.pbx],'Uniqueid':['SIM_BOT_LEG'],'EventID':[str(uuid4())],'Timestamp':['1']}
        observer=AMIObserver(self.r)
        self.assertEqual(observer.normalize(fields).kind,'channel_hangup')
        fields['Uniqueid']=[self.i.channel]
        self.assertEqual(observer.normalize(fields).kind,'caller_hangup')
        fields.update(Event=['Newstate'],ChannelStateDesc=['Ringing'])
        event=observer.normalize(fields);self.assertEqual(event.kind,'channel');self.assertFalse(event.answered)
