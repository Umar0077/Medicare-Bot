import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

from telephony.audiosocket import Frame, encode
from telephony.internal_gateway import PersistentGateway
from telephony.internal_integration import InternalIntegration, LabSuppression
from telephony.models import CallIdentity, CallEvent, Handoff
from telephony.simulator import services_for
from telephony.contract_evidence import ResponseSamples, review_evidence


class ContractEvidenceTests(unittest.TestCase):
    def test_actual_manifest_is_blocked_not_promoted_by_known_versions(self):
        root = Path(__file__).resolve().parents[1]
        evidence = json.loads((root/'deploy/internal-gateway/vicidial-contract-evidence.json').read_text())
        result = review_evidence(evidence)
        self.assertEqual(result['status'], 'BLOCKED_MISSING_EVIDENCE')
        self.assertIn('accepted_rejected_ambiguous_wire_samples', result['missing'])
        self.assertFalse(result['live_control_enabled'])

    def test_exact_fictional_samples_do_not_guess_deployed_responses(self):
        samples = ResponseSamples([(200, b'FICTIONAL_ACK', 'accepted'), (403, b'FICTIONAL_DENIED', 'rejected')])
        self.assertEqual(samples.classify(200, b'FICTIONAL_ACK'), 'accepted')
        for status, body in [(500, b'FICTIONAL_ACK'), (200, b'FICTIONAL_ACK\n'), (200, b'SUCCESS'), (200, b'')]:
            self.assertEqual(samples.classify(status, body), 'unknown')
        with self.assertRaises(ValueError):
            ResponseSamples([(200, b'anything', 'connected')])


class InternalVICIdialTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'suppression.sqlite'
        self.suppression = LabSuppression(self.path)
        self.instances = []
        def factory(transport):
            self.integration.attach(transport)
            services, clients = services_for(transport)
            self.instances.append((transport, clients))
            return services, clients
        self.gateway = PersistentGateway(factory, port=0)
        self.integration = InternalIntegration(self.gateway, self.suppression, available_agents=['SIM_RA_A', 'SIM_RA_B'])
        await self.gateway.start()
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        await self.gateway.close()
        self.assertFalse(self.gateway.bindings)
        self.assertFalse(any(self.gateway.capacity.snapshot().values()))
        self.suppression.close()
        self.temp.cleanup()

    async def wait(self, predicate):
        async with asyncio.timeout(6):
            while not predicate():
                await asyncio.sleep(.01)

    async def connect(self):
        identity = CallIdentity(agent='SIM_RA_A')
        ticket = self.integration.admit(identity, 'SIM_PARTICIPANT', mode='user_first')
        reader, writer = await asyncio.open_connection('127.0.0.1', self.gateway.port)
        self.writers.append(writer)
        writer.write(encode(Frame(1, UUID(ticket['uuid']).bytes)))
        await writer.drain()
        await self.wait(lambda: bool(self.instances) and self.instances[0][0].providers_ready)
        return identity, self.instances[0][0], self.instances[0][1][0], reader, writer

    async def request(self):
        identity, transport, *rest = await self.connect()
        await self.wait(lambda: transport.models_ready)
        self.assertTrue(await transport.lifecycle.consent(True))  # Explicit synthetic consent fixture.
        self.assertTrue(await transport.lifecycle.request_handoff('TRANSFER_READY'))
        return identity, transport, rest

    async def proof(self, identity, transport, *, start=1, bridge='SIM_BRIDGE', attempt=None):
        attempt = attempt or transport.lifecycle.record.attempt_id
        result = False
        for offset, (kind, leg) in enumerate([('answer', identity.channel), ('answer', 'SIM_CLOSER_LEG'),
                                             ('join', identity.channel), ('join', 'SIM_CLOSER_LEG')]):
            result = await self.integration.observe(identity.internal_id, sequence=start+offset, kind=kind,
                leg=leg, bridge=bridge if kind=='join' else None, attempt_id=attempt)
        return result

    async def test_call_bound_two_way_media_and_shared_engine(self):
        identity, transport, client, reader, writer = await self.connect()
        self.assertEqual(transport.identity, identity)
        writer.write(encode(Frame(0x10, bytes(320)*4)))
        await writer.drain()
        await self.wait(lambda: transport.input_frames > 0)
        await client.emit('Hello Lisa. Can you tell me why you are calling?')
        self.assertTrue(await asyncio.wait_for(reader.read(4096), 6))
        await self.wait(lambda: transport.output_frames > 0)
        texts = [e['text'] for e in transport.events if e.get('type')=='transcript' and e.get('speaker')=='bot']
        self.assertTrue(texts)
        self.assertNotIn('How are you doing today?', texts[0])
        self.assertEqual(self.gateway.health()['call_control'], 'mocked')

    async def test_ack_is_not_connection_then_answered_shared_bridge_verifies(self):
        identity, transport, _ = await self.request()
        self.assertEqual(transport.lifecycle.record.handoff, Handoff.PENDING)
        self.assertTrue(await self.proof(identity, transport))
        summary = self.integration.summary(identity.internal_id)
        self.assertEqual(summary['handoff'], 'verified')
        self.assertFalse(summary['actual_vicidial_connection_verified'])
        self.assertEqual(summary['disposition'], 'not_submitted')

    async def test_media_detachment_keeps_call_lease_and_allows_independent_evidence(self):
        identity, transport, _ = await self.request()
        await transport.lifecycle.observe(CallEvent(uuid4(), identity.internal_id, 'transport_eof', self.integration.clock(), identity.pbx, identity.channel))
        await transport.close()
        await self.wait(lambda: not self.gateway.active)
        with self.assertRaisesRegex(ValueError, 'call_lease_already_owned'):
            self.integration.admit(CallIdentity(agent='SIM_RA_A'), 'SIM_OTHER')
        self.assertTrue(await self.proof(identity, transport))
        with self.assertRaisesRegex(ValueError, 'caller_outcome_unresolved'):
            self.integration.release(identity.internal_id)
        await self.integration.observe(identity.internal_id, sequence=5, kind='hangup', leg=identity.channel)
        self.integration.release(identity.internal_id)
        self.assertFalse(self.integration.leases)

    async def test_optout_persists_and_blocks_reentry_after_reopen(self):
        identity, transport, *_ = await self.connect()
        await transport.submit_transcript('Remove me from your calling list.')
        self.assertTrue(self.suppression.blocked('SIM_PARTICIPANT'))
        self.suppression.close()
        self.suppression = LabSuppression(self.path)
        self.integration.suppression = self.suppression
        with self.assertRaisesRegex(ValueError, 'participant_suppressed'):
            self.integration.admit(CallIdentity(agent='SIM_RA_B'), 'SIM_PARTICIPANT')
        self.assertFalse(transport.lifecycle.record.consent)

    async def test_refusal_wins_pending_transfer_and_late_bridge(self):
        identity, transport, _ = await self.request()
        await transport.submit_transcript('I withdraw my consent.')
        self.assertFalse(await self.proof(identity, transport))
        self.assertEqual(transport.lifecycle.record.handoff, Handoff.CANCELLED)

    async def test_ambiguous_consent_cannot_request_transfer(self):
        _, transport, *_ = await self.connect()
        self.assertFalse(await transport.lifecycle.consent(True, ambiguous=True))
        self.assertFalse(await transport.lifecycle.request_handoff('TRANSFER_READY'))
        self.assertFalse(transport.lifecycle.control.requests)

    async def test_gap_and_stale_attempt_never_verify(self):
        identity, transport, _ = await self.request()
        self.assertFalse(await self.proof(identity, transport, attempt=uuid4()))
        self.assertFalse(await self.proof(identity, transport, start=6))
        self.assertTrue(self.integration.summary(identity.internal_id)['observation_gap'])
        self.assertNotEqual(transport.lifecycle.record.handoff, Handoff.VERIFIED)

    async def test_wrong_leg_cannot_mutate_sequence_and_late_evidence_stays_unknown(self):
        identity, transport, _ = await self.request()
        with self.assertRaisesRegex(ValueError, 'unowned_observation_leg'):
            await self.integration.observe(identity.internal_id, sequence=1, kind='hangup', leg='SIM_OTHER_CALLER')
        self.assertEqual(self.integration.leases[identity.internal_id].sequence, 0)
        late = transport.lifecycle.pending_since + self.gateway.config.handoff_timeout + 1
        self.integration.clock = transport.lifecycle.clock = lambda: late
        self.assertFalse(await self.proof(identity, transport))
        self.assertEqual(transport.lifecycle.record.handoff, Handoff.UNKNOWN)

    async def test_wrong_bridge_and_caller_hangup_never_verify(self):
        identity, transport, _ = await self.request()
        attempt = transport.lifecycle.record.attempt_id
        for n, leg in enumerate((identity.channel, 'SIM_CLOSER_LEG'), 1):
            await self.integration.observe(identity.internal_id, sequence=n, kind='answer', leg=leg, attempt_id=attempt)
        for n, leg in enumerate((identity.channel, 'SIM_CLOSER_LEG'), 1):
            await self.integration.observe(identity.internal_id, sequence=n+2, kind='join', leg=leg, bridge='SIM_'+str(n), attempt_id=attempt)
        self.assertNotEqual(transport.lifecycle.record.handoff, Handoff.VERIFIED)
        self.assertFalse(self.integration.summary(identity.internal_id)['observation_gap'])
        await self.integration.observe(identity.internal_id, sequence=5, kind='hangup', leg=identity.channel)
        self.assertFalse(await self.proof(identity, transport, start=6))

    async def test_pending_collision_unavailable_agent_and_expiry(self):
        identity = CallIdentity(agent='SIM_RA_A')
        self.integration.admit(identity, 'SIM_PARTICIPANT')
        with self.assertRaisesRegex(ValueError, 'call_lease_already_owned'):
            self.integration.admit(replace(identity, internal_id=uuid4(), media_id=uuid4()), 'SIM_OTHER')
        with self.assertRaisesRegex(ValueError, 'agent_unavailable'):
            self.integration.admit(CallIdentity(agent='SIM_RA_NOT_ENABLED'), 'SIM_OTHER')
        self.integration.clock = lambda: 1e20
        self.integration.expire()
        self.assertFalse(self.integration.leases)
        self.assertFalse(self.gateway.bindings)
        self.assertFalse(self.gateway.tickets)

    async def test_suppression_failure_stops_and_quarantines_inventory(self):
        _, transport, *_ = await self.connect()
        self.suppression.suppress = lambda _: (_ for _ in ()).throw(OSError('fixture disk failure'))
        await transport.submit_transcript('Do not call me again.')
        self.assertTrue(transport.lifecycle.record.withdrawn)
        self.assertEqual(self.integration.quarantined_agents, self.integration.agents)


if __name__ == '__main__':
    unittest.main()
