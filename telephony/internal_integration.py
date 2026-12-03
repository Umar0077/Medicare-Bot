"""Fictional internal integration seam. No HTTP/AMI writer or production adapter.

The gateway owns media resources; this controller owns the call lease until an
observed caller termination or an explicit unknown-outcome quarantine. Facts are
normalized test evidence, NOT a parser for unverified deployed VICIdial events.
"""
import asyncio
import sqlite3
import time
import threading
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from .models import CallEvent, synthetic_id
from .journal import SyntheticJournal


class LabSuppression:
    """Durable fictional participant suppression; not a production DNC authority."""
    def __init__(self, path):
        path = Path(path)
        if path.is_symlink():
            raise ValueError('suppression_symlink_rejected')
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=.05, check_same_thread=False)
        path.chmod(0o600)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS suppressed (participant TEXT PRIMARY KEY)')
        self.db.commit()

    def blocked(self, participant):
        synthetic_id(participant)
        with self.lock:
            return self.db.execute('SELECT 1 FROM suppressed WHERE participant=?', (participant,)).fetchone() is not None

    def suppress(self, participant):
        synthetic_id(participant)
        with self.lock, self.db:
            self.db.execute('INSERT OR IGNORE INTO suppressed VALUES (?)', (participant,))

    def close(self):
        with self.lock:
            self.db.close()


@dataclass
class InternalLease:
    identity: object
    participant: str
    deadline: float
    lifecycle: object = None
    transport: object = None
    sequence: int = 0
    gap: bool = False
    answered: set = field(default_factory=set)
    bridges: dict = field(default_factory=dict)
    terminal: bool = False
    suppression_error: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class InternalIntegration:
    """Bound admission and independent, bounded synthetic handoff observation.

    Attach from the gateway services factory before ConversationSession starts.
    Only an administrator-reviewed future adapter may normalize real events;
    no network path in this class can submit a VICIdial operation.
    """
    def __init__(self, gateway, suppression, *, available_agents, clock=time.monotonic):
        self.gateway, self.suppression, self.clock = gateway, suppression, clock
        self.agents = frozenset(available_agents)
        if not 1 <= len(self.agents) <= 49:
            raise ValueError('explicit_available_inventory_required')
        for agent in self.agents:
            synthetic_id(agent)
        self.leases = {}
        self.quarantined_agents = set()

    def admit(self, identity, participant, *, mode='bot_first'):
        synthetic_id(participant)
        if self.suppression.blocked(participant):
            raise ValueError('participant_suppressed')
        if identity.agent not in self.agents or identity.agent in self.quarantined_agents:
            raise ValueError('agent_unavailable')
        if len(self.leases) >= self.gateway.config.max_sessions:
            raise ValueError('call_lease_capacity')
        for lease in self.leases.values():
            other = lease.identity
            if identity.internal_id == other.internal_id or (identity.pbx, identity.agent) == (other.pbx, other.agent) or (identity.pbx, identity.native_call) == (other.pbx, other.native_call):
                raise ValueError('call_lease_already_owned')
        ticket = self.gateway.admit(synthetic_only=True, mode=mode, identity=identity)
        self.leases[identity.internal_id] = InternalLease(identity, participant, self.clock()+self.gateway.ttl)
        return ticket

    def attach(self, transport):
        lease = self.leases[transport.identity.internal_id]
        if lease.identity != transport.identity or lease.transport is not None:
            raise ValueError('transport_owner_mismatch')
        lease.transport, lease.lifecycle = transport, transport.lifecycle
        transport.lifecycle.independent_call_observer = True
        # Gateway closes its media journal at detach. The call observer owns a
        # separate bounded in-memory journal until the call lease is released.
        transport.lifecycle.journal = SyntheticJournal(max_events=self.gateway.config.max_events)
        lease.deadline = self.clock()+self.gateway.duration+self.gateway.config.handoff_timeout
        original = transport.lifecycle.withdraw

        async def withdraw(dnc=False):
            # Always stop immediately, even when persistence fails. Failure blocks
            # further admission in this coordinator; no successful write is claimed.
            transport.playout.cancel(transport.playout.generation+1)
            await original(dnc=dnc)
            if dnc:
                try:
                    await asyncio.to_thread(self.suppression.suppress, lease.participant)
                except Exception:
                    lease.suppression_error = True
                    self.quarantined_agents.update(self.agents)
                    await transport.lifecycle.technical_failure('lab_suppression_write_failed')
        transport.lifecycle.withdraw = withdraw

    async def observe(self, call_id, *, sequence, kind, leg, attempt_id=None, bridge=None):
        """Replay fictional, ordered evidence. ACK alone never verifies connection."""
        lease = self.leases[call_id]
        synthetic_id(leg)
        if kind not in {'answer', 'join', 'leave', 'hangup', 'gap'}:
            raise ValueError('unsupported_observation')
        if type(sequence) is not int or sequence <= 0:
            raise ValueError('invalid_observation_sequence')
        if kind in {'join', 'leave'}:
            synthetic_id(bridge)
        if leg not in {lease.identity.channel, 'SIM_CLOSER_LEG'}:
            raise ValueError('unowned_observation_leg')
        async with lease.lock:
            if sequence <= lease.sequence or lease.terminal:
                return False
            if sequence != lease.sequence+1 or kind == 'gap':
                lease.gap = True
            lease.sequence = sequence
            i, lifecycle = lease.identity, lease.lifecycle
            if lifecycle is None:
                raise ValueError('session_not_attached')
            if lease.gap and not lifecycle.observation_gap:
                await lifecycle.observe(CallEvent(uuid4(), i.internal_id, 'connection_gap', self.clock(), i.pbx, i.channel))
            if kind == 'hangup':
                lease.bridges.pop(leg, None)
                lease.answered.discard(leg)
                if leg == i.channel:
                    lease.terminal = True
                    await lifecycle.observe(CallEvent(uuid4(), i.internal_id, 'caller_hangup', self.clock(), i.pbx, i.channel))
                return False
            if attempt_id != lifecycle.record.attempt_id or attempt_id is None:
                return False
            if kind == 'answer':
                lease.answered.add(leg)
            elif kind == 'join':
                lease.bridges[leg] = bridge
            elif kind == 'leave':
                lease.bridges.pop(leg, None)
            await lifecycle.check_timeout()
            past_handoff_deadline = (lifecycle.pending_since is not None and
                self.clock()-lifecycle.pending_since > self.gateway.config.handoff_timeout)
            if lease.gap or self.clock() > lease.deadline or past_handoff_deadline:
                return False
            connected = (lease.answered == {i.channel, 'SIM_CLOSER_LEG'} and
                         lease.bridges.get(i.channel) is not None and
                         lease.bridges.get(i.channel) == lease.bridges.get('SIM_CLOSER_LEG'))
            if not connected:
                return False
            return await lifecycle.observe(CallEvent(uuid4(), i.internal_id, 'handoff_complete', self.clock(), i.pbx, i.channel,
                agent='SIM_CLOSER_AGENT', route='SIM_CLOSER', attempt_id=attempt_id, answered=True, caller_connected=True))

    def summary(self, call_id):
        lease = self.leases[call_id]
        r = lease.lifecycle.record if lease.lifecycle else None
        return {'mode': 'fictional_replay_only', 'live_control_enabled': False,
                'media_closed': bool(lease.transport and lease.transport.closed),
                'caller_terminal_observed': lease.terminal,
                'handoff': r.handoff.value if r else 'not_requested',
                'conversation_outcome': r.conversation_outcome if r else None,
                'disposition': 'not_submitted', 'observation_gap': lease.gap,
                'suppression_write_failed': lease.suppression_error,
                'actual_vicidial_connection_verified': False}

    def release(self, call_id, *, quarantine=False):
        lease = self.leases[call_id]
        if lease.transport and not lease.transport.closed:
            raise ValueError('media_cleanup_pending')
        expired_unused = lease.transport is None and self.clock() > lease.deadline
        if not lease.terminal and not quarantine and not expired_unused:
            raise ValueError('caller_outcome_unresolved')
        if quarantine:
            self.quarantined_agents.add(lease.identity.agent)
        self.gateway.tickets.pop(lease.identity.media_id, None)
        if lease.identity.media_id not in self.gateway.active:
            self.gateway.bindings.pop(lease.identity.media_id, None)
        self.leases.pop(call_id)

    def expire(self):
        for call_id, lease in list(self.leases.items()):
            if self.clock() > lease.deadline and (lease.transport is None or lease.transport.closed):
                self.release(call_id, quarantine=lease.transport is not None)
