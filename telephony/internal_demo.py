"""Opt-in fictional telephone demo using the existing gateway/session/observer.

No SIP, AMI or dialer writer. The listener is always ephemeral and loopback.
The existing same-origin SIP return destination/configuration is not changed.
Normalized bridge observations must be supplied independently of the dialogue.
"""
import asyncio
from dataclasses import replace
import time

from voicebot.config import CampaignConfig
from voicebot.demo_tts import demo_configuration, HelenaTTSManager
from voicebot.session_ports import SessionInput, TransportClosed
from .internal_gateway import PersistentGateway, provider_services
from .internal_integration import InternalIntegration
from .lifecycle import cleanup_resources
from .models import Handoff
from .call_control import SimulatedCallControl

MAX_BOT_SECONDS = 90.0


def demo_campaign(campaign: CampaignConfig) -> CampaignConfig:
    return replace(campaign, natural_demo=True, internal_telephone_demo=True,
        greeting_template="Hi, this is {bot_name}, your AI assistant with {company_name}. "
                          "May I ask two brief questions using fictional information?",
        age_question="How old are you?",
        transfer_consent_question="May I start a simulated handoff to the internal test participant?")


def helena_services(key):
    """Real Nova-3/Helena adapters, constructed only for admitted internal tests."""
    base_factory = provider_services(key)
    def factory(transport):
        services, clients = base_factory(transport)
        campaign, profiles = demo_configuration(services.get_campaign(), key)
        manager = HelenaTTSManager(campaign.tts, profiles, fallback=services.tts_manager, speed=1.15)
        return replace(services, get_campaign=lambda: demo_campaign(campaign), tts_manager=manager), clients
    return factory


class DemoCall:
    def __init__(self, transport, integration, *, clock=time.monotonic):
        self.transport, self.integration, self.clock = transport, integration, clock
        self.started = clock()
        self.deadline = self.started + MAX_BOT_SECONDS
        self.detached_at = None
        self.reason = None
        self.wake = asyncio.Event()
        self.stages = []
        self.services = None
        self.clients = []
        self.cleanup = {}
        self.task = None
        self.completed = False
        self.bot_cleanup_done = False
        self.cleanup_finished = asyncio.Event()

    @property
    def live(self):
        return self.detached_at is None and self.clock() < self.deadline and not self.transport.closed

    def detach_media(self, reason):
        # Synchronous invalidation: no provider, drain or farewell can extend
        # the audio deadline. This writer owns ONLY Lisa's AudioSocket leg.
        if self.detached_at is None:
            self.detached_at = self.clock()
            self.reason = reason
        self.transport.playout.cancel(self.transport.playout.generation + 1)
        self.transport.writer.close()
        self.wake.set()

    def bind(self, services, clients):
        self.clients = clients
        handler = asyncio.current_task()
        def gateway_finished(_):
            record = self.transport.lifecycle.record
            lease = self.integration.leases.get(record.identity.internal_id)
            self.completed = (self.reason == 'connected_handoff' and self.bot_cleanup_done and
                              record.cleanup.value == 'completed' and not record.withdrawn and not record.dnc and
                              lease is not None and not lease.terminal and not lease.gap)
            if self.completed:
                self.stages.append('completed')
            self.cleanup_finished.set()
        handler.add_done_callback(gateway_finished)
        request = self.transport.lifecycle.control.request_handoff
        async def request_handoff(value):
            if not self.live:
                return 'cancelled'
            self.stages.append('requested')
            result = await request(value)
            if result == 'accepted':
                self.stages.append('accepted')
            return result
        self.transport.lifecycle.control.request_handoff = request_handoff
        sink = self.transport.playout.sink
        async def guarded_sink(*args):
            if not self.live:
                raise TransportClosed('demo_media_not_active')
            return await sink(*args)
        self.transport.playout.sink = guarded_sink

        original_stt = services.create_stt
        def stt(key, config, on_result, on_error):
            async def result(value):
                if not self.live:
                    return
                if value.is_final and value.meaningful and not config.min_confidence <= (value.confidence or 0) <= 1:
                    await self.transport._put(SessionInput('transcript', ambiguous=True))
                else:
                    await on_result(value)
            client = original_stt(key, config, result, on_error)
            send = client.send_audio
            async def send_audio(*args, **kwargs):
                if self.live:
                    return await send(*args, **kwargs)
            client.send_audio = send_audio
            return client

        submit = self.transport.submit_transcript
        async def transcript(text, confidence=1., *, ambiguous=False, failed=False):
            if not self.live:
                return False
            if failed or ambiguous or not services.get_campaign().stt.min_confidence <= confidence <= 1:
                # Keep the untrusted text out of both consent and transcript history.
                await self.transport._put(SessionInput('transcript', ambiguous=True))
                return False
            try:
                return await submit(text, confidence, ambiguous=ambiguous, failed=failed)
            finally:
                self.wake.set()
        self.transport.submit_transcript = transcript
        self.services = replace(services, get_campaign=lambda: demo_campaign(services.get_campaign()),
                                create_stt=stt, run_guard=self.run, terminal_handler=self.terminal)
        return self.services

    async def terminal(self, signal):
        if signal != '[TRANSFER]':
            return False
        lifecycle = self.transport.lifecycle
        record = lifecycle.record
        if not record.attempt_id:
            self.stages.append('not_authorized')
        if record.withdrawn or record.dnc:
            return True
        if record.handoff not in {Handoff.PENDING, Handoff.VERIFIED}:
            self.stages.append('failed_or_unknown')
            return False
        # Session stays alive, including STT/refusal monitoring, while ringing.
        while self.live:
            self.wake.clear()
            lease = self.integration.leases[record.identity.internal_id]
            if record.withdrawn or record.dnc:
                return True
            if lease.terminal or lease.gap or lifecycle.observation_gap:
                return False
            connected = (record.handoff == Handoff.VERIFIED and
                lease.answered == {record.identity.channel, 'SIM_CLOSER_LEG'} and
                lease.bridges.get(record.identity.channel) is not None and
                lease.bridges.get(record.identity.channel) == lease.bridges.get('SIM_CLOSER_LEG'))
            if connected:
                self.stages.append('connected')
                self.detach_media('connected_handoff')
                return False
            if record.handoff == Handoff.VERIFIED:
                self.stages.append('connection_no_longer_present')
                return False  # Historical bridge membership cannot prove current continuity.
            await lifecycle.check_timeout()
            if record.handoff == Handoff.VERIFIED:
                continue  # An observation may arrive while timeout inspection awaits its lock.
            if record.handoff != Handoff.PENDING:
                self.stages.append('failed_or_unknown')
                return False
            remaining = min(self.deadline-self.clock(),
                lifecycle.pending_since+lifecycle.config.handoff_timeout-self.clock())
            try:
                await asyncio.wait_for(self.wake.wait(), max(.001, remaining))
            except TimeoutError:
                pass
        return False

    async def run(self, operation):
        self.task = asyncio.create_task(operation)
        timed_out = False
        try:
            done, _ = await asyncio.wait({self.task}, timeout=max(0, self.deadline-self.clock()))
            if not done or (self.reason is None and self.clock() >= self.deadline):
                timed_out = True
                self.detach_media('deadline_90_seconds')
                self.task.cancel()
                await self.transport.lifecycle.expire_bot_session()
            else:
                await self.task
        finally:
            # The outer gateway deadline or terminal waiter can finish first.
            # That ordering must not leave an expired pending handoff authorized.
            if self.reason is None and self.clock() >= self.deadline:
                timed_out = True
                self.detach_media('deadline_90_seconds')
                self.task.cancel()
                await self.transport.lifecycle.expire_bot_session()
            self.detach_media(self.reason or 'conversation_ended')
            if not self.task.done():
                self.task.cancel()
            async def finish_core():
                await asyncio.gather(self.task, return_exceptions=True)
            resources = {'session': finish_core, 'playout': self.transport.playout.close,
                         'tts': self.services.tts_manager.close,
                         'control': self.transport.lifecycle.control.close}
            resources.update({f'stt_{i}': client.close for i, client in enumerate(self.clients)})
            self.cleanup = await cleanup_resources(self.transport.lifecycle.record, resources,
                                                   self.transport.config.cleanup_timeout)
            self.bot_cleanup_done = not timed_out and all(result == 'completed' for result in self.cleanup.values())

    def report(self):
        return {'max_bot_seconds': MAX_BOT_SECONDS, 'reason': self.reason,
                'bot_seconds': round((self.detached_at or self.clock())-self.started, 3),
                'handoff_stages': list(self.stages), 'handoff_completed': self.completed,
                'cleanup': dict(self.cleanup), 'live_call_control': False,
                'native_connection_verified': False}


class InternalTelephoneDemo:
    """Existing authenticated AudioSocket stack with opt-in lab-only policy."""
    def __init__(self, suppression, services_factory, *, control_response='accepted'):
        self.factory = services_factory
        self.control_response = control_response
        self.calls = {}
        self.gateway = PersistentGateway(self._services, port=0, session_seconds=MAX_BOT_SECONDS)
        self.integration = InternalIntegration(self.gateway, suppression,
                                               available_agents={'SIM_RA_A', 'SIM_RA_B'})

    def _services(self, transport):
        self.integration.attach(transport)
        transport.lifecycle.control = SimulatedCallControl(self.control_response)
        call = DemoCall(transport, self.integration)
        self.calls[transport.identity.internal_id] = call
        services, clients = self.factory(transport)
        return call.bind(services, clients), clients

    async def observe(self, call_id, **event):
        call = self.calls[call_id]
        # Late/stale connection evidence cannot resurrect an expired bot session.
        if not call.live and event['kind'] not in {'hangup', 'leave', 'gap'}:
            return False
        try:
            return await self.integration.observe(call_id, **event)
        finally:
            call.wake.set()

    async def close(self):
        await self.gateway.close()
        for call_id, lease in list(self.integration.leases.items()):
            if lease.lifecycle:
                await lease.lifecycle.journal.close()
            self.integration.release(call_id, quarantine=not lease.terminal)
        self.calls.clear()

    async def release(self, call_id):
        """Release observer ownership only after independently observed caller end."""
        lease = self.integration.leases[call_id]
        if lease.identity.media_id in self.gateway.active:
            raise ValueError('session_cleanup_pending')
        await asyncio.wait_for(self.calls[call_id].cleanup_finished.wait(), self.gateway.config.cleanup_timeout)
        report = self.calls[call_id].report()
        self.integration.release(call_id)
        await lease.lifecycle.journal.close()
        self.calls.pop(call_id)
        return report
