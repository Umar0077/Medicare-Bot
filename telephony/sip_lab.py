"""Runnable loopback SIP-lab composition. No VICIdial HTTP or production writer.

Private Asterisk AGI calls this same-UID UNIX interface. Only a pre-enrolled
fictional participant and a single-use ticket can create AudioSocket admission.
The sole return route is the generated private SIP/LAB_RETURN/25003 Dial leg.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import time
import math
from dataclasses import replace
from uuid import UUID

from .ami import AMIParser
from .audiosocket import Frame, encode
from .internal_gateway import PersistentGateway, provider_services
from .internal_integration import InternalIntegration, LabSuppression
from .call_control import SimulatedCallControl
from .models import CallIdentity, Handoff


def alias(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', value):
        raise ValueError('invalid_private_channel_identity')
    return 'SIM_'+hashlib.sha256(value.encode()).hexdigest()[:32]


class SIPLab:
    def __init__(self, state_dir, factory, *, port=9025, return_enabled=False):
        if port in {8380, 9021, 9022, 9023, 9024}:
            raise ValueError('existing_service_port_protected')
        self.state = Path(state_dir)
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.store = LabSuppression(self.state/'suppression.sqlite')
        self.hold = self.state/'reconciliation-required'
        self.factory = factory
        self.gateway = PersistentGateway(self._services, port=port, max_sessions=2)
        self.gateway.config = replace(self.gateway.config, handoff_timeout=30)
        self.integration = InternalIntegration(self.gateway, self.store, available_agents={'SIM_RA_A', 'SIM_RA_B'})
        self.enrollments, self.calls, self.channel_map = {}, {}, {}
        self.return_enabled = return_enabled
        self.observer_ready = False
        self.server = None
        self.clients = set()
        self.reports = []

    def _services(self, transport):
        self.integration.attach(transport)
        # Local intent acknowledgment only: do not validate a SIP return against
        # guessed VICIdial HTTP stage/status/value fields.
        local_intents = SimulatedCallControl()
        transport.lifecycle.control = local_intents
        row=next(row for row in self.calls.values() if row['identity']==transport.identity)
        original_event=transport.send_event
        async def observe_conversation(payload):
            await original_event(payload)
            if payload.get('type')=='transcript' and payload.get('speaker')=='bot':
                row['bot_text']=(row['bot_text']+[str(payload.get('text',''))[:2000]])[-32:]
            if payload.get('type')=='terminal_response':
                row['terminal_response']=(row['terminal_response']+[
                    {k:payload[k] for k in ('phase','generation_id','signal')}])[-16:]
        transport.send_event=observe_conversation
        original_eof=transport.media_eof
        async def observe_eof():
            before=transport.lifecycle.record.handoff.value
            observed=False
            try:
                await original_eof()
                observed=True
            finally:
                record=transport.lifecycle.record
                self._media_evidence(row,'peer_eof',handoff_before=before,handoff_after=record.handoff.value,
                    classification='planned_handoff_detach' if observed and record.termination=='media_detached' else 'unexpected_media_end')
        transport.media_eof=observe_eof
        original_close = transport.close
        close_lock=asyncio.Lock()
        async def close_media():
            async with close_lock:
                if transport.closed:
                    return
                planned=False
                try:
                    terminal=row['terminal_response'][-1] if row['terminal_response'] else {}
                    completed=(terminal.get('phase')=='completed' and terminal.get('signal')=='[TRANSFER]' and
                        terminal.get('generation_id')==transport.ended_generation==transport.playout.generation and
                        not transport.playout.closed and not transport.playout.error and not transport.playout.pending)
                    self._media_evidence(row,'close_started',transfer_playout_completed=completed)
                    await transport.playout.close()
                    lease=self.integration.leases[transport.identity.internal_id]
                    record=transport.lifecycle.record
                    if (completed and self.observer_ready and not lease.gap and not lease.terminal and
                            row['caller'] in row['answered']):
                        planned=await transport.lifecycle.begin_local_media_detach(record.attempt_id,record.consent_revision)
                    # No await between arming and writing END: an earlier EOF
                    # cannot be relabeled as a planned detach.
                    transport.writer.write(encode(Frame(0, b'')))
                    self._media_evidence(row,'end_frame_sent',planned_handoff=planned)
                    await asyncio.wait_for(transport.writer.drain(), 1)
                    self._media_evidence(row,'end_frame_drained')
                except (ConnectionError, OSError, TimeoutError) as exc:
                    self._media_evidence(row,'end_frame_failed',error_type=type(exc).__name__)
                    if (transport.lifecycle.record.termination!='caller_hangup' and
                            (planned or transport.lifecycle.record.termination!='transport_eof')):
                        await transport.lifecycle.technical_failure('media_end_failed')
                except asyncio.CancelledError:
                    self._media_evidence(row,'close_cancelled')
                    raise
                finally:
                    await original_close()
                    await local_intents.close()
                    self._media_evidence(row,'media_closed')
        # Asterisk 18.10's application does not return normally on AudioSocket
        # termination. Send the real protocol end frame; private TryExec then
        # returns to an independent consent gate, never directly to Dial.
        transport.close = close_media
        return self.factory(transport)

    @staticmethod
    def _media_evidence(row,stage,**fields):
        row['media_detach']=(row['media_detach']+[dict(stage=stage,
            elapsed_seconds=round(time.monotonic()-row['created'],3),**fields)])[-16:]

    def enroll(self, participant, agent, mode='user_first'):
        from .models import synthetic_id
        synthetic_id(participant)
        self.expire()
        if self.hold.exists() or len(self.enrollments)+len(self.calls) >= 2:
            raise ValueError('lab_held_or_capacity')
        if agent not in self.integration.agents or mode not in {'bot_first', 'user_first'}:
            raise ValueError('invalid_enrollment')
        if self.store.blocked(participant):
            raise ValueError('participant_suppressed')
        if any(x['agent']==agent for x in self.enrollments.values()):
            raise ValueError('agent_reserved')
        token = secrets.token_hex(32)
        self.enrollments[token] = dict(participant=participant, agent=agent, mode=mode, expires=time.monotonic()+60)
        return {'ticket': token, 'expires_in_seconds': 60}

    def claim(self, ticket, uniqueid):
        self.expire()
        if self.hold.exists():
            raise ValueError('reconciliation_required')
        channel = alias(uniqueid)
        if channel in self.channel_map:
            raise ValueError('channel_already_owned')
        enrollment = self.enrollments.pop(ticket, None)
        if enrollment is None:
            raise ValueError('unknown_expired_or_used_ticket')
        identity = CallIdentity(agent=enrollment['agent'], channel=channel, native_call=channel, linked=channel)
        media = self.integration.admit(identity, enrollment['participant'], mode=enrollment['mode'])
        handle = secrets.token_hex(32)
        self.calls[handle] = {'identity': identity, 'caller': channel, 'closer': None, 'answered': set(),
            'bridges': {}, 'attempt': None, 'issued': False, 'dial_channel': None, 'expires': time.monotonic()+240}
        self.calls[handle].update(guard_id=hashlib.sha256(ticket.encode()).hexdigest(),bot_text=[],guard_stopped=False,
            terminal_response=[],route_attempts=[],media_detach=[],created=time.monotonic())
        self.channel_map[channel] = handle
        # Persist a restart barrier before returning a credential. Removed only
        # after all independently observed caller terminations and media cleanup.
        self.hold.write_text('Unresolved isolated call ownership; reconcile before restart admission.\n')
        return {'handle': handle, 'media_uuid': media['uuid']}

    async def route(self, handle, uniqueid):
        row = self.calls[handle]
        if alias(uniqueid) != row['caller']:
            raise ValueError('route_owner_mismatch')
        lease = self.integration.leases[row['identity'].internal_id]
        lifecycle = lease.lifecycle
        if lifecycle is None:
            row['route_attempts']=(row['route_attempts']+[{'permitted':False,'reasons':['session_not_attached']}])[-8:]
            return {'route': 'DENY'}
        r = lifecycle.record
        checks={'return_disabled':not self.return_enabled,'observer_not_ready':not self.observer_ready,
                'observation_gap':lease.gap or lifecycle.observation_gap,'permit_already_issued':row['issued'],
                'caller_terminal':lease.terminal or r.termination=='caller_hangup',
                'no_explicit_consent':not r.consent,'withdrawn':r.withdrawn,'dnc':r.dnc,
                'technical_failure':r.technical_failure,'conversation_not_transfer_ready':r.conversation_outcome!='TRANSFER_READY',
                'handoff_not_pending':r.handoff!=Handoff.PENDING,
                'handoff_deadline_expired':lifecycle.pending_since is None or time.monotonic()-lifecycle.pending_since>30,
                'caller_not_observed_answered':row['caller'] not in row['answered']}
        reasons=[name for name,blocked in checks.items() if blocked]
        row['route_attempts']=(row['route_attempts']+[{'permitted':not reasons,'reasons':reasons,
            'elapsed_seconds':round(time.monotonic()-row['created'],3),'handoff':r.handoff.value,
            'state':r.state.value}])[-8:]
        if reasons:
            return {'route': 'DENY'}
        row['attempt'], row['issued'] = r.attempt_id, True
        return {'route': '25003'}  # A routing permit, never a connected-call result.

    async def event(self, message):
        """Asterisk 18 private AMI event subset; no synthetic EventID requirement."""
        def one(name, default=None):
            values = message.get(name)
            if values is None:
                return default
            if len(values) != 1:
                raise ValueError('ambiguous_ami_field')
            return values[0]
        name, uid = one('Event'), one('Uniqueid')
        if not uid:
            return
        channel = alias(uid)
        handle = self.channel_map.get(channel)
        if handle is None:
            return
        row = self.calls[handle]
        lease = self.integration.leases[row['identity'].internal_id]
        if name == 'DialBegin' and channel == row['caller']:
            destination = one('DestChannel', '')
            if not row['issued'] or not destination.startswith('SIP/LAB_RETURN-') or row['closer']:
                await self.gap()
                return
            closer = alias(one('DestUniqueid'))
            if closer in self.channel_map:
                await self.gap()
                return
            row['closer'], row['dial_channel'] = closer, destination
            self.channel_map[closer] = handle
        elif name == 'Newstate' and one('ChannelStateDesc') == 'Up':
            row['answered'].add(channel)
        elif name == 'DialEnd' and channel == row['caller'] and row['closer']:
            if alias(one('DestUniqueid')) != row['closer']:
                await self.gap()
                return
            if one('DialStatus') == 'ANSWER':
                row['answered'].add(row['closer'])
        elif name == 'BridgeEnter':
            row['bridges'][channel] = alias(one('BridgeUniqueid'))
        elif name == 'BridgeLeave':
            row['bridges'].pop(channel, None)
            lease.bridges.clear()
        elif name == 'Hangup':
            row['answered'].discard(channel)
            row['bridges'].pop(channel, None)
            if lease.lifecycle:
                await self.integration.observe(row['identity'].internal_id, sequence=lease.sequence+1,
                    kind='hangup', leg=row['caller'] if channel==row['caller'] else 'SIM_CLOSER_LEG')
            if channel == row['caller'] and lease.transport is None:
                lease.terminal = True
            return
        # Reconstruct current membership, not historical boolean flags. One
        # private Dial leg is allowed; no masquerade/conference guessing.
        if not lease.lifecycle or not row['attempt'] or lease.terminal:
            return
        for actual, normalized in ((row['caller'], row['caller']), (row['closer'], 'SIM_CLOSER_LEG')):
            if actual in row['answered'] and normalized not in lease.answered:
                await self.integration.observe(row['identity'].internal_id, sequence=lease.sequence+1,
                    kind='answer', leg=normalized, attempt_id=row['attempt'])
            if actual in row['bridges'] and lease.bridges.get(normalized) != row['bridges'][actual]:
                await self.integration.observe(row['identity'].internal_id, sequence=lease.sequence+1,
                    kind='join', leg=normalized, bridge=row['bridges'][actual], attempt_id=row['attempt'])

    async def gap(self):
        self.observer_ready = False
        for row in self.calls.values():
            lease = self.integration.leases[row['identity'].internal_id]
            lease.gap = True
            if lease.lifecycle:
                lease.lifecycle.observation_gap = True
        if self.calls:
            self.hold.write_text('AMI gap: independent caller ownership reconciliation required.\n')

    def expire(self):
        now = time.monotonic()
        for token, row in list(self.enrollments.items()):
            if row['expires'] <= now:
                self.enrollments.pop(token)
        for handle, row in list(self.calls.items()):
            lease = self.integration.leases[row['identity'].internal_id]
            media_done = lease.transport is None or (lease.transport.closed and lease.identity.media_id not in self.gateway.active)
            if media_done and (lease.terminal or row['expires'] <= now):
                summary = self.integration.summary(lease.identity.internal_id)
                summary['caller_alias'] = row['caller']
                summary['guard_id']=row['guard_id']
                summary['guard_stopped']=row['guard_stopped']
                summary['bot_text']=row['bot_text']
                summary['terminal_response']=row['terminal_response']
                summary['media_detach']=row['media_detach']
                summary['route_attempts']=row['route_attempts']
                summary['return_issued']=row['issued']
                summary['suppression_persisted']=self.store.blocked(lease.participant)
                summary['mode'] = 'isolated_sip_lab'
                summary['handoff_evidence_scope'] = 'private_bot_pbx_bridge_only'
                summary['evidence'] = 'private_asterisk_ami' if self.observer_ready else 'observer_unavailable'
                self.reports = (self.reports+[summary])[-16:]
                quarantine = not lease.terminal or lease.gap or lease.suppression_error
                self.integration.release(lease.identity.internal_id, quarantine=quarantine)
                for channel in (row['caller'], row['closer']):
                    self.channel_map.pop(channel, None)
                self.calls.pop(handle)
                if not self.calls and not quarantine and not self.integration.quarantined_agents:
                    self.hold.unlink(missing_ok=True)

    async def dispatch(self, request):
        op = request.get('op')
        if op in {'guard_status','guard_stop'}:
            expected={'op','ticket'} if op=='guard_status' else {'op','ticket','text','confidence'}
            if set(request)!=expected or not re.fullmatch('[a-f0-9]{64}',request['ticket']):
                raise ValueError('invalid_guard_request')
            key=hashlib.sha256(request['ticket'].encode()).hexdigest()
            row=next((x for x in self.calls.values() if x['guard_id']==key),None)
            if row is None:
                prior=next((x for x in self.reports if x.get('guard_id')==key),None)
                if op=='guard_status' and prior: return {'finished':True,'report':prior}
                raise ValueError('guard_call_not_owned')
            lease=self.integration.leases[row['identity'].internal_id]
            if op=='guard_stop':
                from voicebot.turn_completion import is_immediate_stop_or_optout
                from voicebot.nlu import detect_global_intent
                from voicebot.models import CustomerIntent
                text=request['text']; confidence=request['confidence']
                if (not isinstance(text,str) or len(text)>1000 or not isinstance(confidence,(float,int)) or
                    not math.isfinite(confidence) or not .45<=confidence<=1 or not is_immediate_stop_or_optout(text) or not lease.lifecycle):
                    raise ValueError('explicit_guard_stop_required')
                await lease.lifecycle.withdraw(dnc=detect_global_intent(text)==CustomerIntent.DO_NOT_CALL)
                row['guard_stopped']=True
                return {'stop_required':True,'positive_consent_allowed':False}
            transport=lease.transport
            return {'finished':False,'ready':bool(transport and transport.providers_ready and transport.models_ready),
                    'completed':transport.completion_received if transport else 0,
                    'listening':bool(transport and transport.ended_generation is not None and transport.listening_generation==transport.ended_generation),
                    'return_issued':row['issued'],'bot_text':row['bot_text'],
                    'terminal_response':row['terminal_response'],'route_attempts':row['route_attempts'],
                    'media_detach':row['media_detach'],
                    'conversation_outcome':lease.lifecycle.record.conversation_outcome if lease.lifecycle else None,
                    'handoff':lease.lifecycle.record.handoff.value if lease.lifecycle else 'not_requested'}
        if op == 'health' and set(request)=={'op'}:
            self.expire()
            return {**self.gateway.health(), 'integration': 'isolated_sip_only', 'ami_ready': self.observer_ready,
                'call_control': 'local_sip_intents_no_remote_writer',
                'reconciliation_required': self.hold.exists(), 'calls': len(self.calls),
                'pending_enrollments':len(self.enrollments),
                'reports':[{k:v for k,v in r.items() if k not in {'bot_text','guard_id'}} for r in self.reports],
                'http_required_for_reception': False, 'production_control_enabled': False}
        if op == 'enroll' and set(request)=={'op','participant','agent','mode'}:
            return self.enroll(request['participant'], request['agent'], request['mode'])
        if op=='revoke_unused' and set(request)=={'op','ticket'}:
            return {'revoked':self.enrollments.pop(request['ticket'],None) is not None}
        if op == 'claim' and set(request)=={'op','ticket','uniqueid'}:
            return self.claim(request['ticket'], request['uniqueid'])
        if op == 'route' and set(request)=={'op','handle','uniqueid'}:
            return await self.route(request['handle'], request['uniqueid'])
        raise ValueError('unsupported_private_operation')

    async def client(self, reader, writer):
        try:
            _, uid, _ = struct.unpack('3i', writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid not in {0, os.getuid()}:
                raise ValueError('unauthorized_local_process')
            raw = await asyncio.wait_for(reader.readline(), 3)
            if len(raw)>2048:
                raise ValueError('request_bound')
            reply = await self.dispatch(json.loads(raw))
        except Exception:
            reply = {'error': 'private_request_rejected'}
        try:
            writer.write(json.dumps(reply).encode()+b'\n')
            await asyncio.wait_for(writer.drain(), 2)
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 1)
            except (OSError, TimeoutError):
                pass

    def accept(self, reader, writer):
        if len(self.clients)>=4:
            writer.close()
            return
        task = asyncio.create_task(self.client(reader, writer))
        self.clients.add(task)
        task.add_done_callback(self.clients.discard)

    async def start(self, control_path):
        self.control_path = Path(control_path)
        if self.control_path.exists() or self.control_path.is_symlink():
            raise ValueError('control_path_exists')
        await self.gateway.start()
        self.server = await asyncio.start_unix_server(self.accept, str(self.control_path), limit=4096)
        self.control_path.chmod(0o600)

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for task in list(self.clients):
            task.cancel()
        await asyncio.gather(*self.clients, return_exceptions=True)
        await self.gateway.close()
        self.store.close()
        if hasattr(self, 'control_path'):
            self.control_path.unlink(missing_ok=True)


async def observe_private_ami(lab, port, password):
    """Read-only AMI login on loopback; no action capable of changing a call."""
    if not 1024 <= port <= 65535 or port in {5038, 8380, 9021, 9022, 9023, 9024, 9025}:
        raise ValueError('private_ami_port_required')
    if not re.fullmatch(r'[A-Za-z0-9]{32,128}', password):
        raise ValueError('private_ami_secret_format')
    writer = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', port), 3)
        writer.write(('Action: Login\r\nActionID: lisa-readonly\r\nUsername: lisa-observer\r\nSecret: '+password+'\r\nEvents: on\r\n\r\n').encode())
        await writer.drain()
        parser = AMIParser()
        async with asyncio.timeout(5):
            while not lab.observer_ready:
                data = await reader.read(8192)
                if not data:
                    raise EOFError()
                for message in parser.feed(data):
                    if message.get('ActionID')==['lisa-readonly']:
                        if message.get('Response')!=['Success']:
                            raise ValueError('private_ami_login_rejected')
                        lab.observer_ready = True
        while True:
            try:
                data = await asyncio.wait_for(reader.read(8192), 20)
            except TimeoutError:
                writer.write(b'Action: Ping\r\nActionID: lisa-health\r\n\r\n')
                await writer.drain()
                data = await asyncio.wait_for(reader.read(8192), 5)
            if not data:
                raise EOFError()
            for message in parser.feed(data):
                await lab.event(message)
    finally:
        await lab.gap()
        if writer:
            writer.close()
            await writer.wait_closed()
