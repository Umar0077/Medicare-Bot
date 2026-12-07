"""Fictional dialogue + authenticated loopback PCM; no acoustic/native SIP claim."""
import asyncio
import os
import secrets
import struct
from dataclasses import replace
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from voicebot.config import CampaignConfig
from voicebot.models import SessionContext, ConversationState, FinalOutcome, MedicareCoverage
from voicebot.state_machine import ConversationEngine
from telephony.audiosocket import Frame, encode, AudioSocketParser
from telephony.internal_demo import DemoCall, InternalTelephoneDemo, demo_campaign, helena_services, MAX_BOT_SECONDS
from telephony.internal_integration import LabSuppression
from telephony.models import CallIdentity, Handoff
from telephony.simulator import services_for


class ShortFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = ConversationEngine()
        self.cfg = demo_campaign(CampaignConfig())
        self.ctx = SessionContext(client_id='SIM_PARTICIPANT', campaign_snapshot=self.cfg)

    async def to_consent(self):
        intro = self.engine.start_session(self.ctx, self.cfg, user_first=False)
        self.assertIn('your AI assistant', intro.response_text)
        self.assertIn('fictional information?', intro.response_text)
        self.assertFalse(self.ctx.permission_to_continue)
        for text, state in [('Yes, please.', ConversationState.MEDICARE_QUESTION),
                            ('I have both Part A and Part B.', ConversationState.AGE_QUESTION),
                            ('I am 67.', ConversationState.TRANSFER_CONSENT)]:
            turn = await self.engine.handle_turn(self.ctx, text)
            self.assertEqual(turn.new_state, state)
            self.assertIsNone(turn.signal)
        self.assertFalse(self.ctx.transfer_consent)
        return turn

    async def test_concise_fictional_flow_and_explicit_handoff(self):
        question = await self.to_consent()
        self.assertIn('simulated handoff', question.response_text)
        turn = await self.engine.handle_turn(self.ctx, 'Yes, please.')
        self.assertEqual(turn.signal, '[TRANSFER]')
        self.assertIn('simulated handoff', turn.response_text)
        self.assertNotIn('eligible', turn.response_text)
        self.assertTrue(self.ctx.transfer_consent)
        self.assertEqual(sum('AI assistant' in r['content'] for r in self.ctx.history), 1)

    async def test_unsolicited_information_is_not_permission(self):
        for user_first in (True, False):
            ctx = SessionContext(client_id='SIM_OTHER', campaign_snapshot=self.cfg)
            self.engine.start_session(ctx, self.cfg, user_first=user_first)
            await self.engine.handle_turn(ctx, 'Actually, I have both parts and I am 67.')
            self.assertFalse(ctx.permission_to_continue)
            self.assertEqual(ctx.coverage, MedicareCoverage.UNKNOWN)
            self.assertIsNone(ctx.age)
            self.assertEqual(ctx.state, ConversationState.WAITING_GREETING_RESPONSE)

    async def test_uncertainty_and_repeat_do_not_advance_or_grant_consent(self):
        await self.to_consent()
        for text in ('Yes, maybe.', 'Yes, if it is free.'):
            turn = await self.engine.handle_turn(self.ctx, text)
            self.assertIsNone(turn.signal)
            self.assertFalse(self.ctx.transfer_consent)
        turn = await self.engine.clarify_uncertain(self.ctx)
        self.assertEqual(turn.new_state, ConversationState.TRANSFER_CONSENT)
        self.assertTrue(turn.confirmation_required)
        turn = await self.engine.handle_turn(self.ctx, 'Please repeat the question.')
        self.assertEqual(turn.new_state, ConversationState.TRANSFER_CONSENT)
        self.assertNotIn('AI assistant', turn.response_text)

    async def test_ambiguous_age_requires_confirmation(self):
        self.engine.start_session(self.ctx, self.cfg, user_first=False)
        await self.engine.handle_turn(self.ctx, 'Yes')
        await self.engine.handle_turn(self.ctx, 'Both Part A and Part B')
        turn = await self.engine.handle_turn(self.ctx, 'I think I am sixty five or sixty six')
        self.assertIsNone(turn.signal)
        self.assertFalse(self.ctx.transfer_consent)
        self.assertEqual(self.ctx.state, ConversationState.AGE_CLARIFICATION)
        self.assertTrue(self.ctx.age_ambiguous)
        self.assertIsNone(self.ctx.age)
        turn = await self.engine.handle_turn(self.ctx, 'I am 67.')
        self.assertEqual(turn.new_state, ConversationState.TRANSFER_CONSENT)

    async def test_refusal_and_optout_always_win(self):
        for text, outcome in [('No thank you', FinalOutcome.NOT_INTERESTED),
                               ('I withdraw my consent', FinalOutcome.NOT_INTERESTED),
                               ('Do not call me again', FinalOutcome.DO_NOT_CALL)]:
            ctx = SessionContext(client_id='SIM_OTHER', campaign_snapshot=self.cfg)
            self.engine.start_session(ctx, self.cfg, user_first=False)
            turn = await self.engine.handle_turn(ctx, text)
            self.assertEqual(turn.final_outcome, outcome)
            self.assertEqual(turn.signal, '[DROP]')

    async def test_real_provider_configuration_preserves_helena_and_nova(self):
        services, _ = helena_services('fictional-not-a-key')(SimpleNamespace())
        cfg = services.get_campaign()
        self.assertEqual((cfg.stt.provider, cfg.stt.model), ('deepgram', 'nova-3'))
        self.assertEqual(services.tts_manager._config.model, 'aura-2-helena-en')
        self.assertEqual(services.tts_manager.speed, 1.15)
        self.assertFalse(cfg.screening.enabled)
        self.assertEqual(MAX_BOT_SECONDS, 90)
        await services.tts_manager.close()


class SilentMic:
    """Deterministic test adapter: does not claim real speech/VAD accuracy."""
    def __init__(self, settings): self.settings = settings; self.last_voiced_mono = 0
    open = False
    probability = 0.
    state = SimpleNamespace(value='WAITING_FOR_SPEECH')
    def reset(self): pass
    def process(self, *args, **kwargs): return []
    def snapshot(self): return {'gate_state': self.state.value}


class FictionalHumanBridge:
    """Test-only independent 8 kHz PCM bridge; explicitly not SIP/VICIdial."""
    def __init__(self):
        self.tokens = {role: secrets.token_urlsafe(24) for role in ('caller', 'closer')}
        self.peers = {}
        self.tasks = set()
        self.ready = asyncio.Event()
        self.server = None

    async def start(self):
        def accepted(reader, writer):
            task = asyncio.create_task(self.handle(reader, writer))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        self.server = await asyncio.start_server(accepted, '127.0.0.1', 0, limit=1024)
        return self.server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        try:
            line = await asyncio.wait_for(reader.readline(), 1)
            role, token = line.decode('ascii').strip().split(':')
            if role not in self.tokens or not secrets.compare_digest(self.tokens.pop(role), token):
                return
            self.peers[role] = writer
            if len(self.peers) == 2: self.ready.set()
            await asyncio.wait_for(self.ready.wait(), 2)
            other = self.peers['closer' if role == 'caller' else 'caller']
            while True:
                frame = await reader.readexactly(320)
                other.write(frame); await other.drain()
        except (ValueError, UnicodeError, asyncio.IncompleteReadError, ConnectionError, TimeoutError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    async def close(self):
        self.server.close(); await self.server.wait_closed()
        for writer in self.peers.values(): writer.close()
        for task in self.tasks: task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


class TelephoneDemoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = LabSuppression(Path(self.temp.name)/'suppression.sqlite')
        self.instances = []
        self.block_tts = False
        self.block_stt = self.block_engine = False
        self.stt_cancelled = self.engine_cancelled = False
        self.generation_cancelled = False
        self.tts_closed = False
        self.hold = asyncio.Event()
        self.writers = []
        self.tasks = []
        self.runtime = None

    async def asyncTearDown(self):
        self.hold.set()
        for writer in self.writers:
            writer.close()
        if self.runtime:
            await self.runtime.close()
            self.assertFalse(self.runtime.gateway.active)
            self.assertFalse(self.runtime.gateway.bindings)
            self.assertFalse(any(self.runtime.gateway.capacity.snapshot().values()))
        for task in self.tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.store.close()
        self.temp.cleanup()

    def factory(self, transport):
        services, clients = services_for(transport)
        campaign = services.get_campaign()
        # Permit the deadline test to reach 90 rather than the separate idle rule.
        campaign = replace(campaign, stt=replace(campaign.stt, session_timeout_seconds=120))
        synth = services.tts_manager.synthesize_incremental
        close = services.tts_manager.close
        async def tts(*args, **kwargs):
            if self.block_tts:
                try: await self.hold.wait()
                except asyncio.CancelledError: self.generation_cancelled = True; raise
            async for result in synth(*args, **kwargs): yield result
        async def close_tts():
            self.tts_closed = True
            await close()
        services.tts_manager.synthesize_incremental = tts
        services.tts_manager.close = close_tts
        create_stt = services.create_stt
        def stt(*args, **kwargs):
            client = create_stt(*args, **kwargs)
            if self.block_stt:
                async def connect():
                    try: await self.hold.wait()
                    except asyncio.CancelledError: self.stt_cancelled = True; raise
                client.connect = connect
            return client
        if self.block_engine:
            async def think(*args):
                try: await self.hold.wait()
                except asyncio.CancelledError: self.engine_cancelled = True; raise
            services.engine.handle_turn = think
        self.instances.append((transport, clients))
        return replace(services, get_campaign=lambda: campaign, create_microphone=SilentMic, create_stt=stt), clients

    async def wait(self, condition, seconds=8):
        async with asyncio.timeout(seconds):
            while not condition(): await asyncio.sleep(.005)

    async def call(self, response='accepted', mode='bot_first', wait_ready=True):
        self.runtime = InternalTelephoneDemo(self.store, self.factory, control_response=response)
        await self.runtime.gateway.start()
        self.identity = CallIdentity(agent='SIM_RA_A')
        ticket = self.runtime.integration.admit(self.identity, 'SIM_PARTICIPANT', mode=mode)
        reader, writer = await asyncio.open_connection('127.0.0.1', self.runtime.gateway.port)
        self.writer = writer; self.writers.append(writer)
        writer.write(encode(Frame(1, UUID(ticket['uuid']).bytes))); await writer.drain()
        self.frames = []
        async def drain():
            parser = AudioSocketParser(require_handshake=False)
            while data := await reader.read(4096): self.frames.extend(parser.feed(data))
        self.tasks.append(asyncio.create_task(drain()))
        async def silence():
            try:
                while not writer.is_closing():
                    writer.write(encode(Frame(0x10, bytes(320)))); await writer.drain(); await asyncio.sleep(.02)
            except (ConnectionError, OSError): pass
        self.tasks.append(asyncio.create_task(silence()))
        await self.wait(lambda: self.instances and (not wait_ready or self.instances[0][0].providers_ready))
        self.transport, self.clients = self.instances[0]
        self.policy = self.runtime.calls[self.identity.internal_id]
        if mode == 'bot_first' and not self.block_tts and wait_ready:
            await self.wait(lambda: self.transport.turn_completed(1))
        return self.transport

    async def say(self, text, **kwargs):
        count = self.transport.completion_received
        await self.transport.submit_transcript(text, **kwargs)
        await self.wait(lambda: self.transport.completion_received > count or self.transport.closed)
        if not self.transport.closed:
            await self.wait(lambda: self.transport.turn_completed(count+1))

    async def to_handoff(self, response='accepted'):
        await self.call(response)
        for text in ['Yes, please.', 'I have both Part A and Part B.', 'I am 67.', 'Yes, please.']:
            await self.say(text)
        await self.wait(lambda: bool(self.transport.lifecycle.record.attempt_id))

    async def proof(self, start=1, attempt=None):
        attempt = attempt or self.transport.lifecycle.record.attempt_id
        result = False
        for n, (kind, leg) in enumerate([('answer', self.identity.channel), ('answer', 'SIM_CLOSER_LEG'),
                                        ('join', self.identity.channel), ('join', 'SIM_CLOSER_LEG')], start):
            result = await self.runtime.observe(self.identity.internal_id, sequence=n, kind=kind,
                leg=leg, attempt_id=attempt, bridge='SIM_BRIDGE' if kind == 'join' else None)
        return result

    async def finish(self):
        await self.wait(lambda: not self.runtime.gateway.active)
        await asyncio.wait_for(self.policy.cleanup_finished.wait(), 2)
        self.assertFalse(any(self.runtime.gateway.capacity.snapshot().values()))
        self.assertTrue(self.tts_closed)
        self.assertTrue(all(not c.connected for c in self.clients))

    async def test_ack_keeps_bot_listening_until_independent_connection(self):
        # Reproduce connection observations arriving before the terminal waiter.
        gate = asyncio.Event()
        terminal = DemoCall.terminal
        async def delayed_terminal(policy, signal):
            await gate.wait()
            return await terminal(policy, signal)
        with patch.object(DemoCall, 'terminal', delayed_terminal):
            await self.to_handoff()
            self.assertEqual(self.transport.lifecycle.record.handoff, Handoff.PENDING)
            self.assertFalse(self.transport.closed)
            self.assertTrue(self.clients[0].connected)
            self.assertEqual(len(self.transport.lifecycle.control.requests), 1)
            self.assertFalse(await self.transport.lifecycle.request_handoff('TRANSFER_READY'))
            self.assertTrue(await self.proof())
            gate.set()
            await self.finish()
        self.assertEqual(self.policy.stages, ['requested', 'accepted', 'connected', 'completed'])
        self.assertFalse(self.transport.lifecycle.control.hangups)
        self.assertTrue(self.policy.completed)

    async def test_failed_handoff_never_claims_connected(self):
        await self.to_handoff('failed')
        await self.finish()
        self.assertEqual(self.transport.lifecycle.record.handoff, Handoff.FAILED)
        self.assertNotIn('connected', self.policy.stages)
        self.assertFalse(self.policy.completed)

    async def test_bridge_leave_before_detachment_does_not_claim_completion(self):
        gate = asyncio.Event()
        terminal = DemoCall.terminal
        async def delayed_terminal(policy, signal):
            await gate.wait()
            return await terminal(policy, signal)
        with patch.object(DemoCall, 'terminal', delayed_terminal):
            await self.to_handoff()
            self.assertTrue(await self.proof())
            await self.runtime.observe(self.identity.internal_id, sequence=5, kind='leave',
                leg='SIM_CLOSER_LEG', bridge='SIM_BRIDGE',
                attempt_id=self.transport.lifecycle.record.attempt_id)
            gate.set()
            await self.finish()
        self.assertFalse(self.policy.completed)
        self.assertIn('connection_no_longer_present', self.policy.stages)
        self.assertFalse(self.transport.lifecycle.control.hangups)

    async def test_deadline_cancels_pending_handoff_and_rejects_late_proof(self):
        with patch('telephony.internal_demo.MAX_BOT_SECONDS', 4):
            await self.to_handoff()
            await self.finish()
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')
        self.assertEqual(self.transport.lifecycle.record.handoff, Handoff.CANCELLED)
        self.assertFalse(self.transport.lifecycle.record.consent)
        self.assertFalse(await self.proof())
        self.assertFalse(self.policy.completed)
        self.assertFalse(self.transport.lifecycle.control.hangups)

    async def test_terminal_waiter_reaching_deadline_first_still_revokes_consent(self):
        await self.to_handoff()
        self.policy.clock = lambda: self.policy.deadline + .001
        self.policy.wake.set()
        await self.finish()
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')
        self.assertFalse(self.transport.lifecycle.record.consent)
        self.assertEqual(self.transport.lifecycle.record.conversation_outcome, 'DEMO_TIMEOUT')
        self.assertFalse(self.policy.completed)

    async def test_withdrawal_during_pending_handoff_wins_late_connection(self):
        await self.to_handoff()
        await self.transport.submit_transcript('I withdraw my consent.')
        self.assertFalse(await self.proof())
        await self.finish()
        self.assertFalse(self.policy.completed)
        self.assertEqual(self.transport.lifecycle.record.conversation_outcome, 'NOT_INTERESTED')
        self.assertTrue(self.transport.lifecycle.control.cancelled)

    async def test_optout_acknowledgment_and_durable_fictional_suppression(self):
        await self.call()
        await self.say('Do not call me again.')
        await self.finish()
        self.assertTrue(self.store.blocked('SIM_PARTICIPANT'))
        self.assertEqual(self.transport.lifecycle.record.conversation_outcome, 'DO_NOT_CALL')
        self.assertTrue(any(e.get('type') == 'terminal_response' and e.get('phase') == 'completed' for e in self.transport.events))

    async def test_low_confidence_cannot_supply_permission_and_gets_clarification(self):
        await self.call()
        await self.say('Yes', confidence=.1)
        self.assertEqual(self.transport.stage, 'WAITING_GREETING_RESPONSE')
        texts = [e['text'] for e in self.transport.events if e.get('type') == 'transcript' and e.get('speaker') == 'bot']
        self.assertIn("didn't catch", texts[-1])
        self.assertFalse(self.transport.lifecycle.record.consent)

    async def test_deadline_cancels_blocked_tts_and_does_not_reset_on_input(self):
        self.block_tts = True
        with patch('telephony.internal_demo.MAX_BOT_SECONDS', 1.25):
            await self.call(mode='user_first')
            deadline = self.policy.deadline
            await self.transport.submit_transcript('Hello')
            await asyncio.sleep(.2)
            await self.transport.submit_transcript('Please repeat')
            self.assertEqual(self.policy.deadline, deadline)
            await self.finish()
        self.assertTrue(self.generation_cancelled)
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')
        self.assertLess(self.policy.detached_at-self.policy.started, 1.45)
        self.assertEqual(self.transport.lifecycle.record.conversation_outcome, 'DEMO_TIMEOUT')
        self.assertFalse(self.transport.lifecycle.record.consent)

    async def test_disconnect_during_generation_cancels_bot_without_handoff(self):
        await self.call()
        self.block_tts = True
        await self.transport.submit_transcript('Yes')
        await asyncio.sleep(.1)
        self.writer.close(); await self.writer.wait_closed()
        await self.finish()
        self.assertTrue(self.generation_cancelled)
        self.assertFalse(self.transport.lifecycle.control.requests)

    async def test_bot_detaches_but_two_way_participant_pcm_continues(self):
        await self.to_handoff()
        bridge = FictionalHumanBridge()
        peers = {}
        try:
            port = await bridge.start()
            for role in ('caller', 'closer'):
                token = bridge.tokens[role]
                reader, writer = await asyncio.open_connection('127.0.0.1', port)
                peers[role] = (reader, writer)
                writer.write(f'{role}:{token}\n'.encode()); await writer.drain()
            await asyncio.wait_for(bridge.ready.wait(), 2)
            # Distinct non-silent PCM payloads prove both directions, not just
            # energy or an ACK. The bridge lifetime is independent of Lisa.
            packets = {'caller': struct.pack('<160h', *[i*10 for i in range(160)]),
                       'closer': struct.pack('<160h', *[-i*13 for i in range(160)])}
            async def exchange(count):
                for _ in range(count):
                    for role, (_, writer) in peers.items(): writer.write(packets[role]); await writer.drain()
                    for role, (reader, _) in peers.items():
                        data = await asyncio.wait_for(reader.readexactly(320), 1)
                        self.assertEqual(data, packets['closer' if role == 'caller' else 'caller'])
                    await asyncio.sleep(.02)
            await exchange(3)
            self.assertTrue(await self.proof())
            await self.finish()
            bot_frames = self.transport.output_frames
            stt_bytes = [c.audio_bytes_sent for c in self.clients]
            await exchange(25)
            # Even after the old bot deadline, it does not own these participants.
            self.policy.clock = lambda: self.policy.deadline+1
            await exchange(5)
            self.assertEqual(bot_frames, self.transport.output_frames)
            self.assertEqual(stt_bytes, [c.audio_bytes_sent for c in self.clients])
            self.assertTrue(self.policy.completed)
            self.assertFalse(self.transport.lifecycle.control.hangups)
            self.assertTrue(all(not w.is_closing() for _, w in peers.values()))
            self.evidence = {'mode': 'mocked_bridge_loopback_pcm',
                'pcm_format': '8000 Hz mono PCM16LE, 320-byte frames',
                'before_detach_frames_each_direction': 3, 'after_detach_frames_each_direction': 30,
                'payloads_match_exactly': True, 'bot_hangup_requests': 0,
                'bot': self.policy.report()}
            await self.runtime.observe(self.identity.internal_id, sequence=5, kind='hangup', leg=self.identity.channel)
            await self.runtime.release(self.identity.internal_id)
            self.assertFalse(self.runtime.integration.leases)
            self.assertFalse(self.runtime.calls)
        finally:
            for _, writer in peers.values(): writer.close()
            await bridge.close()

    async def test_ack_without_bridge_expires_without_a_connected_claim(self):
        await self.to_handoff()
        self.transport.lifecycle.pending_since = time.monotonic()-self.runtime.gateway.config.handoff_timeout-1
        self.policy.wake.set()
        await self.finish()
        self.assertFalse(self.policy.completed)
        self.assertEqual(self.transport.lifecycle.record.handoff, Handoff.UNKNOWN)
        self.assertNotIn('connected', self.policy.stages)

    async def test_wrong_or_incomplete_connection_evidence_cannot_detach_bot(self):
        await self.to_handoff()
        self.assertFalse(await self.runtime.observe(self.identity.internal_id, sequence=1,
            kind='answer', leg='SIM_CLOSER_LEG', attempt_id=self.transport.lifecycle.record.attempt_id))
        self.assertFalse(self.transport.closed)
        self.assertFalse(self.policy.completed)
        with self.assertRaisesRegex(ValueError, 'unowned_observation_leg'):
            await self.runtime.observe(self.identity.internal_id, sequence=2, kind='answer', leg='SIM_OTHER')
        self.assertFalse(self.transport.closed)

    async def test_deadline_includes_provider_initialization(self):
        self.block_stt = True
        with patch('telephony.internal_demo.MAX_BOT_SECONDS', 1.25):
            await self.call(mode='user_first', wait_ready=False)
            await self.finish()
        self.assertTrue(self.stt_cancelled)
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')

    async def test_deadline_cancels_conversation_processing(self):
        self.block_engine = True
        with patch('telephony.internal_demo.MAX_BOT_SECONDS', 1.25):
            await self.call()
            await self.transport.submit_transcript('Yes, please.')
            await self.finish()
        self.assertTrue(self.engine_cancelled)
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')
        self.assertFalse(self.policy.completed)

    @unittest.skipUnless(os.getenv('LISA_VERIFY_REAL_DEADLINE') == '1', 'opt-in 90-second wall-clock verification')
    async def test_real_ninety_second_deadline_with_stalled_provider(self):
        self.block_tts = True
        await self.call(mode='user_first')
        await self.transport.submit_transcript('Hello')
        await self.wait(lambda: not self.runtime.gateway.active, seconds=94)
        self.assertEqual(self.policy.reason, 'deadline_90_seconds')
        elapsed = self.policy.detached_at-self.policy.started
        self.assertGreaterEqual(elapsed, 90)
        self.assertLess(elapsed, 90.25)  # Scheduler tolerance, not an extension of the gate.
        self.assertTrue(self.generation_cancelled)
        self.assertTrue(all(not c.connected for c in self.clients))
        self.assertFalse(any(self.runtime.gateway.capacity.snapshot().values()))
        print(f'ACTUAL_DEADLINE_MEASUREMENT bot_seconds={elapsed:.4f} queued={self.transport.playout.queue.qsize()}')
        self.evidence = {'bot_seconds': elapsed, 'configured_limit_seconds': 90,
                         'generation_cancelled': True, 'provider_streams_closed': True,
                         'remaining_capacity': self.runtime.gateway.capacity.snapshot()}
