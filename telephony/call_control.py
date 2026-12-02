"""Narrow simulated intent/result contracts; never contains an HTTP client."""
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID
from .models import CallRecord


@dataclass(frozen=True)
class HandoffRequest:
    call_id: UUID
    attempt_id: UUID
    consent_revision: int
    destination: str = 'SIM_CLOSER'
    def __post_init__(self):
        if any(not isinstance(v,UUID) or v.version!=4 for v in (self.call_id,self.attempt_id)) or self.consent_revision<1:
            raise ValueError('invalid_handoff_identity')
        if self.destination!='SIM_CLOSER': raise ValueError('unapproved_destination')


@dataclass(frozen=True)
class HangupRequest:
    call_id: UUID
    operation_id: UUID
    def __post_init__(self):
        if any(not isinstance(v,UUID) or v.version!=4 for v in (self.call_id,self.operation_id)): raise ValueError('invalid_hangup_identity')


class CallControl(Protocol):
    async def request_handoff(self, request: HandoffRequest) -> str: ...
    async def cancel(self, attempt_id: UUID) -> None: ...
    async def request_hangup(self, request: HangupRequest) -> str: ...
    async def close(self) -> None: ...


class SimulatedCallControl:
    def __init__(self, response='accepted', delay=0):
        if response not in {'accepted','rejected','failed','unknown'}: raise ValueError('Invalid simulated response')
        self.response=response; self.delay=delay; self.requests={}; self.cancelled=set(); self.hangups={}; self.closed=False

    async def request_handoff(self, request):
        import asyncio
        if self.closed or request.destination!='SIM_CLOSER': raise ValueError('control_disabled_or_destination_rejected')
        if request.attempt_id in self.cancelled: return 'cancelled'
        previous=self.requests.get(request.attempt_id)
        if previous is None and len(self.requests)>=64: raise ValueError('control_capacity')
        if previous and previous!=request: raise ValueError('idempotency_conflict')
        self.requests[request.attempt_id]=request
        await asyncio.sleep(self.delay)
        return 'cancelled' if request.attempt_id in self.cancelled else self.response

    async def cancel(self, attempt_id):
        if attempt_id not in self.cancelled and len(self.cancelled)>=64: raise ValueError('control_capacity')
        self.cancelled.add(attempt_id)
    async def request_hangup(self, request):
        if self.closed: raise RuntimeError('control_closed')
        previous=self.hangups.get(request.operation_id)
        if previous is None and len(self.hangups)>=64: raise ValueError('control_capacity')
        if previous and previous!=request: raise ValueError('idempotency_conflict')
        self.hangups[request.operation_id]=request
        return 'acknowledged'  # Caller termination still needs an observation.
    async def close(self): self.closed=True


class DispositionRecorder(Protocol):
    async def synchronize(self, record: CallRecord) -> None: ...


class SimulatedDispositionRecorder:
    def __init__(self): self.records={}
    async def synchronize(self, record):
        value={'conversation':record.conversation_outcome,'handoff':record.handoff.value,
               'termination':record.termination,'dnc':record.dnc}
        key=record.identity.internal_id
        if key not in self.records and len(self.records)>=64: raise ValueError('disposition_capacity')
        if key in self.records and self.records[key]!=value: raise ValueError('disposition_conflict')
        self.records[key]=value; record.disposition='simulated_synchronized'
