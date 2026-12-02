import asyncio
import unittest
from telephony.config import SimulationConfig
from telephony.capacity import Capacity
from telephony.registry import CallRegistry
from telephony.interop import LoopbackTransport
from telephony.simulator import run_one
from telephony.native_lab import InternalTestGateway, MockCloserEndpoint
from telephony.models import CallIdentity
from telephony.audiosocket import Frame, encode
from uuid import uuid4


class DelayedAcknowledgmentTransport(LoopbackTransport):
    async def send_event(self, payload):
        if payload.get('action') == 'listening':
            await asyncio.sleep(.08)
        await super().send_event(payload)

    async def _put(self, message):
        if message.kind == 'playout_complete':
            await asyncio.sleep(.08)
        await super()._put(message)

    async def submit_transcript(self, *args, **kwargs):
        if self.completion_received < self.playout.completed:
            raise AssertionError('script_advanced_before_core_consumed_playout_completion')
        if self.playout.completed and self.listening_generation != self.ended_generation:
            raise AssertionError('script_advanced_before_core_listening_transition')
        return await super().submit_transcript(*args, **kwargs)


class FinalPlayoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_script_waits_for_core_completion_consumption(self):
        cfg = SimulationConfig()
        registry = CallRegistry(Capacity(cfg))
        result = await run_one(cfg, registry, scenario='handoff', transport_factory=DelayedAcknowledgmentTransport)
        self.assertEqual(result['conversation_outcome'], 'TRANSFER_READY')
        self.assertEqual(result['cleanup'], 'completed')
        self.assertFalse(registry.entries)


class NativeBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_unregistered_uuid_rejected_and_cleaned_before_session(self):
        gateway = InternalTestGateway()
        writer = None
        try:
            port = await gateway.start()
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            writer.write(encode(Frame(1, uuid4().bytes)))
            await writer.drain()
            with self.assertRaisesRegex(ValueError, 'unexpected_uuid'):
                await asyncio.wait_for(gateway.result, 3)
            self.assertFalse(gateway.registry.entries)
            self.assertFalse(any(gateway.capacity.snapshot().values()))
            self.assertEqual(await reader.read(), b'')
        finally:
            if writer:
                writer.close()
                await writer.wait_closed()
            await gateway.close()

    async def test_25003_mock_contract_and_ambiguous_responses(self):
        registry = CallRegistry(Capacity(SimulationConfig()))
        identity = CallIdentity()
        owner = registry.expect(identity)
        fields = dict(function='ra_call_control', stage='EXTENSIONTRANSFER',
                      agent_user=identity.agent, value=identity.native_call,
                      phone_number='25003', status='RAXFER')
        for response in ('accepted', 'rejected', 'unknown'):
            endpoint = MockCloserEndpoint(identity, registry, response)
            result = await endpoint.invoke(fields)
            self.assertEqual(result['result'], response)
            self.assertFalse(result['answered'])
            self.assertFalse(result['caller_connected'])
            with self.assertRaisesRegex(ValueError, 'reconciliation'):
                await endpoint.invoke(fields)
        for changes in ({'phone_number': '25002'}, {'phone_number': 'SIM_OTHER'},
                        {'val': 'RAXFER'}, {'agent_user': 'SIM_WRONG'},
                        {'value': 'SIM_STALE'}, {'status': 'TOOLONG'}):
            with self.assertRaises(ValueError):
                await MockCloserEndpoint(identity, registry).invoke({**fields, **changes})
        registry.release(identity.internal_id, owner)
        with self.assertRaises(ValueError):
            await MockCloserEndpoint(identity, registry).invoke(fields)
