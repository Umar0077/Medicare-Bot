"""Persistent internal AudioSocket gateway; no dialer client or scripted dialogue.

Admission uses a private UNIX control socket and short-lived single-use UUIDs.
Only the composition root selects real providers. Tests inject offline services.
"""
import asyncio
import json
import os
from pathlib import Path
import struct
import time
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID, uuid4
from voicebot.config import CampaignConfig, STTConfig, TTSConfig, VoiceProfile
from voicebot.monitoring import MetricsCollector
from voicebot.session import ConversationSession, SessionServices
from voicebot.smart_mic import SmartMicrophone
from voicebot.state_machine import ConversationEngine
from voicebot.stt import create_deepgram_client
from voicebot.tts import TTSManager
from voicebot.turn_completion import is_immediate_stop_or_optout
from voicebot.nlu import detect_global_intent
from voicebot.models import CustomerIntent
from .capacity import Capacity
from .config import SimulationConfig
from .journal import SyntheticJournal
from .lifecycle import CallLifecycle, cleanup_resources
from .models import CallIdentity, CallRecord
from .native_lab import NativeLabTransport
from .registry import CallRegistry
from .vicidial import SimulatedRemoteAgentControl


def provider_services(key):
    """Per-session providers, defaults identical to Lisa. Never import main.py."""
    def factory(transport):
        campaign = CampaignConfig(stt=STTConfig(provider='deepgram', model='nova-3',
                                              deepgram_api_key=key, strict_deepgram=True), tts=TTSConfig())
        profile = VoiceProfile('default_synthetic', 'Emma', 'edge_tts', 'en-US-EmmaNeural', authorized=True)
        manager = TTSManager(campaign.tts, {'default_synthetic': profile})
        clients = []
        def stt(api_key, config, on_result, on_error):
            async def observed(result):
                if (result.is_final and result.meaningful and (result.confidence or 0) >= .45
                        and is_immediate_stop_or_optout(result.text)):
                    await transport.submit_transcript(result.text, result.confidence)
                    return
                if transport.lifecycle.record.withdrawn:
                    return
                await on_result(result)
            client = create_deepgram_client(api_key, config, observed, on_error)
            clients.append(client)
            return client
        async def prewarm(*args, **kwargs):
            # No unsolicited network traffic before an admitted session.
            pass
        return SessionServices(lambda: campaign, ConversationEngine(), manager, MetricsCollector(),
                               SimpleNamespace(model=None, model_name='unavailable'), stt, SmartMicrophone, prewarm), clients
    return factory


class InternalTransport(NativeLabTransport):
    """Retain a sanitized failure signal even if the bounded event deque rotates."""
    reported_error = False
    caller_only_audio = True

    async def submit_transcript(self, text, confidence=1., *, ambiguous=False, failed=False):
        if self.lifecycle.record.withdrawn and not (detect_global_intent(text)==CustomerIntent.DO_NOT_CALL
                and not self.lifecycle.record.dnc):
            # Do not let repeated provider finals cancel the terminal acknowledgment.
            return False
        return await super().submit_transcript(text, confidence, ambiguous=ambiguous, failed=failed)

    async def send_event(self, payload):
        if payload.get('type') == 'error':
            self.reported_error = True
        await super().send_event(payload)


class PersistentGateway:
    def __init__(self, services_factory, *, port=9024, max_sessions=2, ticket_ttl=60,
                 session_seconds=180, clock=time.monotonic):
        if port != 0 and not 1024 <= port <= 65535 or port in {8380, 9021, 9022, 9023}:
            raise ValueError('unapproved_gateway_port')
        if not 1 <= max_sessions <= 4 or not 1 <= ticket_ttl <= 120 or not 1 <= session_seconds <= 600:
            raise ValueError('invalid_resource_limit')
        self.factory, self.port, self.clock = services_factory, port, clock
        self.ttl, self.duration = ticket_ttl, session_seconds
        self.config = replace(SimulationConfig(), max_sessions=max_sessions, max_pending=max_sessions,
                              provider_budget=max_sessions, global_queue_frames=max_sessions*200)
        self.capacity = Capacity(self.config)
        self.registry = CallRegistry(self.capacity)
        self.tickets, self.active = {}, {}
        self.bindings = {}  # Optional fictional identity, owned through media cleanup.
        self.tasks, self.controls = set(), set()
        self.server = self.admin = None
        self.control_path = None
        self.stopping = False
        self.accepted = self.completed = self.rejected = self.errors = 0
        self.last_error = None

    def expire(self):
        for uid, (expiry, _) in list(self.tickets.items()):
            if expiry <= self.clock():
                self.tickets.pop(uid)
                self.bindings.pop(uid, None)

    def admit(self, *, synthetic_only=False, mode='bot_first', identity=None):
        self.expire()
        if synthetic_only is not True or mode not in ('bot_first', 'user_first'):
            raise ValueError('synthetic_authorization_and_valid_mode_required')
        if self.stopping or len(self.active)+len(self.tickets) >= self.config.max_sessions:
            raise ValueError('admission_capacity')
        if identity is not None:
            if not isinstance(identity, CallIdentity):
                raise ValueError('validated_fictional_identity_required')
            if any(identity.internal_id == other.internal_id or identity.media_id == other.media_id or
                   (identity.pbx, identity.agent) == (other.pbx, other.agent) or
                   (identity.pbx, identity.native_call) == (other.pbx, other.native_call)
                   for other in self.bindings.values()):
                raise ValueError('call_or_agent_already_bound')
        uid = identity.media_id if identity else uuid4()
        if uid in self.tickets or uid in self.active:
            raise ValueError('duplicate_admission')
        if identity:
            self.bindings[uid] = identity
        self.tickets[uid] = (self.clock()+self.ttl, mode)
        return {'uuid': str(uid), 'expires_in_seconds': self.ttl, 'mode': mode}

    def health(self):
        self.expire()
        return {'service': 'medicare-internal-gateway', 'ready': bool(self.server and self.server.is_serving() and not self.stopping),
                'port': self.port, 'admissions': len(self.tickets), 'active_sessions': len(self.active),
                'capacity': self.capacity.snapshot(), 'accepted': self.accepted, 'completed': self.completed,
                'rejected': self.rejected, 'errors': self.errors, 'call_control': 'mocked',
                'last_error_type': self.last_error,
                'provider_connectivity': 'not_probed', 'stt': 'nova-3', 'voice': 'en-US-EmmaNeural', 'rate': '+20%'}

    async def start(self, control_path=None):
        # Binding is the atomic availability check: never use SO_REUSEPORT.
        self.server = await asyncio.start_server(self._accept, '127.0.0.1', self.port, limit=8192)
        self.port = self.server.sockets[0].getsockname()[1]
        try:
            if control_path:
                path = Path(control_path)
                if path.exists() or path.is_symlink():
                    raise ValueError('control_socket_path_already_exists')
                self.admin = await asyncio.start_unix_server(self._control_accept, str(path), limit=2048)
                self.control_path = path
                path.chmod(0o600)
        except BaseException:
            self.server.close()
            await self.server.wait_closed()
            raise
        return self.port

    def _control_accept(self, reader, writer):
        if self.stopping or len(self.controls) >= 4:
            writer.close()
            return
        task = asyncio.create_task(self._control(reader, writer))
        self.controls.add(task)
        task.add_done_callback(self.controls.discard)

    async def _control(self, reader, writer):
        try:
            import socket
            _, uid, _ = struct.unpack('3i', writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid not in (0, os.getuid()):
                raise ValueError('unauthorized_local_operator')
            line = await asyncio.wait_for(reader.readline(), 3)
            if len(line) > 1024:
                raise ValueError('request_too_large')
            request = json.loads(line)
            if request == {'op': 'health'}:
                response = self.health()
            elif set(request) <= {'op', 'synthetic_only', 'mode'} and request.get('op') == 'admit':
                response = self.admit(synthetic_only=request.get('synthetic_only'), mode=request.get('mode', 'bot_first'))
            elif set(request) == {'op', 'uuid'} and request['op'] == 'revoke':
                uid = UUID(request['uuid'])
                self.tickets.pop(uid, None)
                if uid not in self.active:
                    self.bindings.pop(uid, None)
                task = self.active.get(uid)
                if task and not task.done() and not task.cancelling():
                    task.cancel()
                response = {'revoked': True}
            else:
                raise ValueError('invalid_operation')
            writer.write(json.dumps(response).encode()+b'\n')
            await asyncio.wait_for(writer.drain(), 3)
        except Exception:
            # Never echo submitted UUIDs, credentials or arbitrary exception text.
            try:
                writer.write(b'{"error":"control_request_rejected"}\n')
                await asyncio.wait_for(writer.drain(), 1)
            except (OSError, RuntimeError, TimeoutError):
                pass
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 1)
            except (OSError, TimeoutError):
                pass

    def _accept(self, reader, writer):
        if self.stopping or len(self.tasks) >= self.config.max_sessions+4:
            self.rejected += 1
            writer.close()
            return
        task = asyncio.create_task(self._handle(reader, writer))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _handle(self, reader, writer):
        transport = services = owner = identity = record = journal = control = None
        clients, children = [], []
        uid = None
        failure = None
        try:
            header = await asyncio.wait_for(reader.readexactly(19), 3)
            if header[:3] != b'\x01\x00\x10':
                raise ValueError('invalid_handshake')
            uid = UUID(bytes=header[3:])
            self.expire()
            ticket = self.tickets.pop(uid, None)
            if not ticket or uid in self.active or len(self.active) >= self.config.max_sessions:
                raise ValueError('invalid_or_used_admission')
            self.active[uid] = asyncio.current_task()
            identity = self.bindings.get(uid) or CallIdentity(media_id=uid)
            owner = self.registry.expect(identity)
            record = CallRecord(identity)
            journal = SyntheticJournal()
            control = SimulatedRemoteAgentControl(identity, self.registry)
            lifecycle = CallLifecycle(record, control, journal, self.config)
            transport = InternalTransport(identity, owner, self.registry, lifecycle, self.config,
                                           writer=writer, bot_first=ticket[1]=='bot_first')
            await transport.feed_media(header)
            services, clients = self.factory(transport)
            self.accepted += 1
            async def receive():
                while not transport.closed:
                    try:
                        data = await asyncio.wait_for(reader.read(4096), self.config.idle_timeout)
                    except ConnectionError:
                        # A peer reset is a disconnect, never transfer/answer evidence.
                        await transport.media_eof()
                        return
                    if not data:
                        await transport.media_eof()
                        return
                    await transport.feed_media(data)
                    if transport.parser.ended:
                        return
            core = asyncio.create_task(ConversationSession(services).run(transport, 'INTERNAL_SYNTHETIC', session_id=str(identity.conversation_id)))
            incoming = asyncio.create_task(receive())
            children = [core, incoming]
            async with asyncio.timeout(self.duration):
                done, _ = await asyncio.wait(children, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            self.completed += 1
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if owner:
                failure = type(exc).__name__
            else:
                self.rejected += 1
        finally:
            handler_task = asyncio.current_task()
            async def finalize_session():
                nonlocal failure
                async def stop_children():
                    for task in children:
                        if not task.done() and not task.cancelling():
                            task.cancel()
                    await asyncio.gather(*children, return_exceptions=True)
                if transport:
                    resources = {'tasks': stop_children, 'media': transport.close, 'playout': transport.playout.close,
                        'decoder': transport.decoder.close, 'input_resampler': transport.input_resampler.close,
                        'output_resampler': transport.output_resampler.close, 'input_framer': transport.input_framer.close,
                        'output_framer': transport.output_framer.close, 'control': control.close}
                    if services:
                        resources['tts'] = services.tts_manager.close
                    resources.update({f'stt_{i}': client.close for i, client in enumerate(clients)})
                    cleanup = await cleanup_resources(record, resources, self.config.cleanup_timeout)
                    if any(value != 'completed' for value in cleanup.values()):
                        failure = failure or 'CleanupFailure'
                    if transport.reported_error or (record.technical_failure and record.termination != 'transport_eof'):
                        failure = failure or 'SessionReportedError'
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 1)
                except (OSError, TimeoutError):
                    pass
                if identity and owner:
                    self.registry.release(identity.internal_id, owner)
                if journal:
                    await journal.close()
                if failure:
                    self.errors += 1
                    self.last_error = failure
                # A rejected replay must not release the original session's ownership.
                if uid and self.active.get(uid) is handler_task:
                    self.active.pop(uid, None)
                    self.bindings.pop(uid, None)
            cleanup_task = asyncio.create_task(finalize_session())
            try:
                await asyncio.shield(cleanup_task)
            except asyncio.CancelledError:
                # Shutdown can arrive after media already entered cleanup.
                # Finish independent releases before allowing the handler to exit.
                await cleanup_task

    async def close(self):
        self.stopping = True
        self.tickets.clear()
        for server in (self.server, self.admin):
            if server:
                server.close()
        for task in list(self.tasks | self.controls):
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(*(self.tasks | self.controls), return_exceptions=True)
        self.bindings.clear()
        for server in (self.server, self.admin):
            if server:
                await server.wait_closed()
        if self.control_path:
            self.control_path.unlink(missing_ok=True)
