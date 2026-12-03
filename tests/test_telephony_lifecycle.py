import asyncio
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
from telephony.config import SimulationConfig
from telephony.models import CallIdentity,CallRecord,CallEvent,CallState,Handoff,Cleanup
from telephony.call_control import SimulatedCallControl,SimulatedDispositionRecorder
from telephony.lifecycle import CallLifecycle,cleanup_resources
from telephony.journal import SyntheticJournal
from telephony.vicidial import ProductionAdapterDisabled


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_caller_hangup_survives_late_media_eof(self):
        await self.l.observe(self.event(kind='caller_hangup'))
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.termination,'caller_hangup')
    def test_nonfinite_evidence_and_invalid_attempt_rejected(self):
        for value in (float('nan'),float('inf')):
            with self.assertRaises(ValueError):self.event(timestamp=value)
        with self.assertRaises(ValueError):self.event(attempt_id='not-a-uuid')
    async def asyncSetUp(self):
        self.now=0.; self.cfg=SimulationConfig(handoff_timeout=.1)
        self.record=CallRecord(CallIdentity()); self.control=SimulatedCallControl()
        self.journal=SyntheticJournal();self.l=CallLifecycle(self.record,self.control,self.journal,self.cfg,lambda:self.now)
        await self.l.prepare();await self.l.ready()
    async def pending(self):
        await self.l.consent(True);self.assertTrue(await self.l.request_handoff('TRANSFER_READY'))
    def event(self,**kwargs):
        i=self.record.identity
        values=dict(event_id=uuid4(),call_id=i.internal_id,kind='handoff_complete',timestamp=1.,pbx=i.pbx,
                    channel=i.channel,agent=self.cfg.closer_agent,route=self.cfg.closer,
                    attempt_id=self.record.attempt_id,answered=True,caller_connected=True)
        values.update(kwargs);return CallEvent(**values)
    async def test_ack_is_pending_not_verified(self):
        await self.pending();self.assertEqual(self.record.handoff,Handoff.PENDING)
        self.assertEqual(self.record.state,CallState.PENDING)
    async def arm_detach(self):
        self.l.independent_call_observer=True
        await self.pending()
        return await self.l.begin_local_media_detach(self.record.attempt_id,self.record.consent_revision)
    async def test_expected_media_detach_preserves_pending_not_connection(self):
        self.assertTrue(await self.arm_detach())
        for _ in range(2):await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.PENDING)
        self.assertEqual(self.record.state,CallState.PENDING)
        self.assertEqual(self.record.termination,'media_detached')
        self.assertFalse(await self.l.observe(self.event(caller_connected=False)))
        self.assertTrue(await self.l.observe(self.event()))
    async def test_unplanned_eof_cannot_be_reclassified_after_the_fact(self):
        self.l.independent_call_observer=True
        await self.pending()
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertFalse(await self.l.begin_local_media_detach(self.record.attempt_id,self.record.consent_revision))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
    async def test_local_detach_requires_current_attempt_revision_and_observer(self):
        await self.pending()
        args=(self.record.attempt_id,self.record.consent_revision)
        self.assertFalse(await self.l.begin_local_media_detach(*args))
        self.l.independent_call_observer=True
        self.assertFalse(await self.l.begin_local_media_detach(uuid4(),args[1]))
        self.assertFalse(await self.l.begin_local_media_detach(args[0],args[1]+1))
        self.assertTrue(await self.l.begin_local_media_detach(*args))
        self.record.consent_revision+=1
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
    async def test_caller_hangup_overrides_planned_detach(self):
        self.assertTrue(await self.arm_detach())
        await self.l.observe(self.event(kind='caller_hangup'))
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.termination,'caller_hangup')
        self.assertEqual(self.record.state,CallState.ENDING)
        self.assertFalse(await self.l.observe(self.event()))
    async def test_withdrawal_invalidates_planned_detach(self):
        self.assertTrue(await self.arm_detach())
        await self.l.withdraw(dnc=True)
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.CANCELLED)
        self.assertTrue(self.record.dnc)
        self.assertFalse(self.record.consent)
        self.assertFalse(await self.l.observe(self.event()))
    async def test_observer_gap_invalidates_planned_detach(self):
        self.assertTrue(await self.arm_detach())
        await self.l.observe(self.event(kind='connection_gap'))
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
        self.assertFalse(await self.l.observe(self.event()))
    async def test_deadline_not_extended_by_planned_detach(self):
        self.assertTrue(await self.arm_detach())
        self.now=1
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
    async def test_media_write_failure_invalidates_planned_detach(self):
        self.assertTrue(await self.arm_detach())
        await self.l.technical_failure('media_end_failed')
        await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
        self.assertFalse(await self.l.observe(self.event()))
    async def test_no_consent_or_nontransfer_cannot_submit(self):
        self.assertFalse(await self.l.request_handoff('TRANSFER_READY'))
        await self.l.consent(True)
        self.assertFalse(await self.l.request_handoff('NOT_INTERESTED'));self.assertFalse(self.control.requests)
    async def test_complete_evidence_required_and_duplicate_idempotent(self):
        await self.pending()
        for change in ({'answered':False},{'caller_connected':False},{'agent':'SIM_WRONG'},
                       {'route':'SIM_WRONG'},{'attempt_id':uuid4()},{'timestamp':-1}):
            self.assertFalse(await self.l.observe(self.event(**change)))
        event=self.event();self.assertTrue(await self.l.observe(event));self.assertFalse(await self.l.observe(event))
        self.assertEqual(self.record.handoff,Handoff.VERIFIED)
    async def test_wrong_call_never_correlates(self):
        with self.assertRaises(ValueError):await self.l.observe(self.event(call_id=uuid4()))
    async def test_withdrawal_before_submission_and_ambiguous_consent(self):
        self.assertFalse(await self.l.consent(True,ambiguous=True))
        self.assertFalse(await self.l.consent(True,technical_failure=True))
        await self.l.withdraw();self.assertFalse(await self.l.consent(True));self.assertFalse(await self.l.request_handoff('TRANSFER_READY'))
    async def test_withdrawal_during_delayed_ack(self):
        self.control.delay=.05;await self.l.consent(True)
        request=asyncio.create_task(self.l.request_handoff('TRANSFER_READY'));await asyncio.sleep(.01)
        await self.l.withdraw(dnc=True);await request
        self.assertEqual(self.record.handoff,Handoff.CANCELLED);self.assertTrue(self.record.dnc)
        self.assertFalse(await self.l.observe(self.event()));self.assertEqual(len(self.control.requests),1)
    async def test_timeout_unknown_no_retry(self):
        await self.pending();self.now=1;await self.l.check_timeout()
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN)
        self.assertFalse(await self.l.request_handoff('TRANSFER_READY'));self.assertEqual(len(self.control.requests),1)
    async def test_observation_gap_requires_reconciliation(self):
        await self.pending();await self.l.observe(self.event(kind='connection_gap'))
        self.assertFalse(await self.l.observe(self.event()))
        await self.l.observe(self.event(kind='reconciled'));self.assertTrue(await self.l.observe(self.event()))
    async def test_failure_and_transport_eof_are_not_success(self):
        await self.pending();await self.l.observe(self.event(kind='transport_eof'))
        self.assertEqual(self.record.handoff,Handoff.UNKNOWN);self.assertEqual(self.record.termination,'transport_eof')
        self.assertFalse(await self.l.observe(self.event()))
    async def test_verified_handoff_survives_cleanup_and_late_failure(self):
        await self.pending();await self.l.observe(self.event());await self.l.observe(self.event(kind='handoff_failed'))
        await self.l.withdraw(dnc=True)
        self.assertEqual(self.record.handoff,Handoff.VERIFIED);self.assertTrue(self.record.dnc)
    async def test_rejected_failed_and_ambiguous_control(self):
        for reply,outcome in [('rejected',Handoff.FAILED),('failed',Handoff.FAILED),('unknown',Handoff.UNKNOWN)]:
            r=CallRecord(CallIdentity());l=CallLifecycle(r,SimulatedCallControl(reply),SyntheticJournal(),self.cfg)
            await l.prepare();await l.ready();await l.consent(True);await l.request_handoff('TRANSFER_READY')
            self.assertEqual(r.handoff,outcome)
    async def test_cleanup_independent_bounded_and_not_a_hangup(self):
        await self.pending();await self.l.observe(self.event());ran=[]
        async def fail():raise OSError('synthetic')
        async def hang():await asyncio.Event().wait()
        async def good():ran.append('good')
        result=await cleanup_resources(self.record,{'failure':fail,'timeout':hang,'success':good},.01)
        self.assertEqual(result,{'failure':'OSError','timeout':'TimeoutError','success':'completed'})
        self.assertEqual(ran,['good']);self.assertEqual(self.record.cleanup,Cleanup.FAILED)
        self.assertEqual(self.record.handoff,Handoff.VERIFIED);self.assertIsNone(self.record.termination)
    async def test_disposition_conflicts_are_explicit(self):
        d=SimulatedDispositionRecorder();await d.synchronize(self.record)
        self.record.termination='caller_hangup'
        with self.assertRaises(ValueError):await d.synchronize(self.record)
    async def test_journal_rejects_free_text_and_bounds_disk(self):
        with tempfile.TemporaryDirectory() as td:
            j=SyntheticJournal(Path(td)/'synthetic.jsonl',max_events=1)
            with self.assertRaises(ValueError):j.record(self.record.identity.internal_id,'secret=abc','active','ending')
            j.record(self.record.identity.internal_id,'ending','active','ending')
            with self.assertRaises(RuntimeError):j.record(self.record.identity.internal_id,'ending','active','ending')
            self.assertIn('"synthetic": true',j.path.read_text());await j.close()
    async def test_production_adapter_is_nonexecutable(self):
        p=ProductionAdapterDisabled()
        with self.assertRaises(RuntimeError):await p.request_handoff(None)
        with self.assertRaises(RuntimeError):await p.synchronize(self.record)
