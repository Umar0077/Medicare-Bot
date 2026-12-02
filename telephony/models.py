"""Synthetic identities and independent conversation/call outcomes."""
from dataclasses import dataclass, field
from enum import Enum
from uuid import UUID, uuid4
import re
import math


def synthetic_id(value: str) -> str:
    if not re.fullmatch(r"SIM_[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("Only synthetic SIM_ identifiers are accepted")
    return value


class CallState(str, Enum):
    ADMITTED="admitted"
    PREPARING="media_preparing"
    PROVIDERS_READY="providers_ready"
    ACTIVE="active"
    REQUESTED="handoff_requested"
    PENDING="handoff_pending"
    VERIFIED="handoff_verified"
    FAILED="handoff_failed"
    UNKNOWN="outcome_unknown"
    ENDING="ending"


class Handoff(str, Enum):
    NONE="not_requested"
    PENDING="pending"
    VERIFIED="verified"
    FAILED="failed"
    CANCELLED="cancelled"
    UNKNOWN="unknown"


class Cleanup(str, Enum):
    PENDING="pending"
    COMPLETED="completed"
    FAILED="failed"


@dataclass(frozen=True)
class CallIdentity:
    internal_id: UUID = field(default_factory=uuid4)
    conversation_id: UUID = field(default_factory=uuid4)
    media_id: UUID = field(default_factory=uuid4)
    pbx: str = "SIM_PBX"
    channel: str = field(default_factory=lambda:'SIM_CH_'+uuid4().hex)
    linked: str = field(default_factory=lambda:'SIM_LINK_'+uuid4().hex)
    agent: str = field(default_factory=lambda:'SIM_RA_'+uuid4().hex)
    campaign: str = "SIM_CAMPAIGN"
    native_call: str = field(default_factory=lambda:'SIM_CALL_'+uuid4().hex)
    lead: str | None = None

    def __post_init__(self):
        for value in (self.internal_id,self.conversation_id,self.media_id):
            if not isinstance(value,UUID) or value.version != 4: raise ValueError("UUIDv4 required")
        for value in (self.pbx,self.channel,self.linked,self.agent,self.campaign,self.native_call): synthetic_id(value)
        if self.lead is not None: synthetic_id(self.lead)


@dataclass
class CallRecord:
    identity: CallIdentity
    state: CallState = CallState.ADMITTED
    conversation_outcome: str | None = None
    handoff: Handoff = Handoff.NONE
    termination: str | None = None
    cleanup: Cleanup = Cleanup.PENDING
    disposition: str = "not_synchronized"
    consent_revision: int = 0
    consent: bool = False
    withdrawn: bool = False
    dnc: bool = False
    technical_failure: bool = False
    attempt_id: UUID | None = None


@dataclass(frozen=True)
class CallEvent:
    event_id: UUID
    call_id: UUID
    kind: str
    timestamp: float
    pbx: str
    channel: str
    agent: str | None = None
    route: str | None = None
    attempt_id: UUID | None = None
    answered: bool = False
    caller_connected: bool = False

    def __post_init__(self):
        if any(not isinstance(v,UUID) or v.version!=4 for v in (self.event_id,self.call_id)):
            raise ValueError("UUIDv4 required")
        if not math.isfinite(self.timestamp): raise ValueError('Nonfinite event timestamp')
        if self.attempt_id is not None and (not isinstance(self.attempt_id,UUID) or self.attempt_id.version!=4):
            raise ValueError('UUIDv4 attempt required')
        synthetic_id(self.pbx); synthetic_id(self.channel)
        if self.agent is not None: synthetic_id(self.agent)
        if self.route is not None: synthetic_id(self.route)
        if not re.fullmatch(r'[a-z_]{1,40}',self.kind): raise ValueError('Invalid event category')
