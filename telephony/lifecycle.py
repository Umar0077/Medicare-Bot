"""Synthetic call lifecycle. Conversation termination does not own the telephone."""
import asyncio
import time
from uuid import uuid4
from .models import CallState,Handoff,Cleanup
from .call_control import HandoffRequest


class CallLifecycle:
    def __init__(self,record,control,journal,config,clock=time.monotonic):
        self.record=record; self.control=control; self.journal=journal; self.config=config; self.clock=clock
        self.lock=asyncio.Lock(); self.seen=set(); self.pending_since=None; self.cancel_errors=[]
        self.observation_gap=False
        self.independent_call_observer=False
        self._local_media_detach=None

    def _pending_detach_safe(self):
        r=self.record
        return (self.independent_call_observer and r.state==CallState.PENDING and
                r.handoff==Handoff.PENDING and r.attempt_id is not None and r.consent and
                r.conversation_outcome=='TRANSFER_READY' and not r.withdrawn and not r.dnc and
                not r.technical_failure and not self.observation_gap and
                r.termination in {None,'media_detached'} and self.pending_since is not None and
                self.clock()-self.pending_since<=self.config.handoff_timeout)

    async def begin_local_media_detach(self,attempt_id,consent_revision):
        """Opt-in for a completed local playout; never authorizes or verifies a route.

        Only the private SIP adapter uses this, immediately before sending END.
        An unplanned EOF retains the existing unknown-outcome behavior.
        """
        async with self.lock:
            r=self.record
            if (not self._pending_detach_safe() or r.termination is not None or
                    (attempt_id,consent_revision)!=(r.attempt_id,r.consent_revision)):
                return False
            self._local_media_detach=(attempt_id,consent_revision)
            self._transition(r.state,'local_media_detach_started')
            return True

    def _transition(self,state,event,error='none'):
        r=self.record; previous=r.state; r.state=state
        self.journal.record(r.identity.internal_id,event,previous.value,state.value,
                            outcome=r.handoff.value,cleanup=r.cleanup.value,error=error)

    async def prepare(self):
        async with self.lock:
            if self.record.state!=CallState.ADMITTED: raise ValueError('invalid_prepare')
            self._transition(CallState.PREPARING,'media_preparing')

    async def ready(self):
        async with self.lock:
            if self.record.state!=CallState.PREPARING: raise ValueError('invalid_readiness')
            self._transition(CallState.PROVIDERS_READY,'providers_ready')
            self._transition(CallState.ACTIVE,'conversation_active')

    async def consent(self,confirmed,*,ambiguous=False,technical_failure=False):
        async with self.lock:
            r=self.record
            if r.withdrawn or r.dnc or r.state!=CallState.ACTIVE: return False
            r.consent=confirmed is True and not ambiguous and not technical_failure
            r.consent_revision+=1
            return r.consent

    async def request_handoff(self,conversation_outcome):
        async with self.lock:
            r=self.record
            if (conversation_outcome!='TRANSFER_READY' or r.state!=CallState.ACTIVE or not r.consent
                    or r.withdrawn or r.dnc or r.technical_failure or self.observation_gap): return False
            r.conversation_outcome=conversation_outcome; r.attempt_id=uuid4(); r.handoff=Handoff.PENDING
            attempt=r.attempt_id; revision=r.consent_revision; self.pending_since=self.clock()
            self._transition(CallState.REQUESTED,'handoff_requested')
        try:
            result=await asyncio.wait_for(self.control.request_handoff(HandoffRequest(r.identity.internal_id,attempt,revision)),self.config.handoff_timeout)
        except TimeoutError: result='unknown'
        except Exception: result='failed'
        async with self.lock:
            if r.attempt_id!=attempt or r.withdrawn or r.dnc or r.handoff!=Handoff.PENDING: return False
            if result=='accepted': self._transition(CallState.PENDING,'control_acknowledged')
            elif result=='unknown': r.handoff=Handoff.UNKNOWN; self._transition(CallState.UNKNOWN,'control_unknown')
            elif result=='cancelled': r.handoff=Handoff.CANCELLED; self._transition(CallState.ENDING,'control_cancelled')
            else: r.handoff=Handoff.FAILED; self._transition(CallState.FAILED,'control_failed')
            return result=='accepted'

    async def withdraw(self,dnc=False):
        async with self.lock:
            r=self.record; r.withdrawn=True; r.dnc=r.dnc or dnc; r.consent=False; r.consent_revision+=1
            r.conversation_outcome='DO_NOT_CALL' if r.dnc else 'NOT_INTERESTED'
            attempt=r.attempt_id
            if r.handoff!=Handoff.VERIFIED:
                r.handoff=Handoff.CANCELLED if attempt else Handoff.NONE
                self._transition(CallState.ENDING,'consent_withdrawn')
            else:
                # Preserve verified history; record withdrawal without pretending a completed handoff was undone.
                self._transition(r.state,'withdrawal_after_handoff')
        if attempt:
            try: await asyncio.wait_for(self.control.cancel(attempt),self.config.cleanup_timeout)
            except Exception as exc: self.cancel_errors.append(type(exc).__name__)

    async def technical_failure(self,category='technical_failure'):
        async with self.lock:
            r=self.record; r.technical_failure=True
            if not r.dnc and not r.withdrawn: r.conversation_outcome='TECHNICAL_ERROR'
            if r.handoff==Handoff.PENDING: r.handoff=Handoff.UNKNOWN
            if r.handoff!=Handoff.VERIFIED: self._transition(CallState.ENDING,'technical_failure',category)

    async def observe(self,event):
        async with self.lock:
            r=self.record; i=r.identity
            if (event.call_id,event.pbx,event.channel)!=(i.internal_id,i.pbx,i.channel): raise ValueError('unmatched_event')
            if event.event_id in self.seen: return False
            if len(self.seen)>=self.config.max_events: raise ValueError('event_capacity')
            self.seen.add(event.event_id)
            if event.kind=='connection_gap':
                self.observation_gap=True
                if r.handoff==Handoff.PENDING: r.handoff=Handoff.UNKNOWN; self._transition(CallState.UNKNOWN,'observation_gap')
            elif event.kind=='reconciled': self.observation_gap=False
            elif event.kind=='handoff_complete':
                valid=(r.state in {CallState.REQUESTED,CallState.PENDING,CallState.UNKNOWN} and
                       r.handoff in {Handoff.PENDING,Handoff.UNKNOWN} and not self.observation_gap and
                       not r.withdrawn and not r.dnc and not r.technical_failure and r.consent and
                       event.attempt_id==r.attempt_id and event.agent==self.config.closer_agent and event.route==self.config.closer and
                       event.answered and event.caller_connected and self.pending_since is not None and event.timestamp>=self.pending_since)
                if not valid: return False
                r.handoff=Handoff.VERIFIED; self._transition(CallState.VERIFIED,'handoff_verified')
            elif event.kind in {'caller_hangup','transport_eof'}:
                if (event.kind=='transport_eof' and self._pending_detach_safe() and
                        self._local_media_detach==(r.attempt_id,r.consent_revision)):
                    # The private PBX is leaving AudioSocket to ask the route
                    # gate. This is neither lost call ownership nor a handoff.
                    r.termination='media_detached'
                    self._transition(r.state,'local_media_detach_observed')
                    return True
                # Observed caller disconnect is stronger evidence than media EOF.
                if r.termination!='caller_hangup': r.termination=event.kind
                if r.handoff==Handoff.PENDING: r.handoff=Handoff.UNKNOWN
                if r.handoff!=Handoff.VERIFIED:
                    # Media detachment is not proof the caller left the PBX.
                    # Independent, correlated answer/bridge evidence may still arrive.
                    state = CallState.UNKNOWN if (self.independent_call_observer and event.kind=='transport_eof' and
                        r.handoff==Handoff.UNKNOWN and r.termination!='caller_hangup') else CallState.ENDING
                    self._transition(state,event.kind)
            elif event.kind=='handoff_failed' and r.handoff==Handoff.PENDING and event.attempt_id==r.attempt_id:
                r.handoff=Handoff.FAILED; self._transition(CallState.FAILED,'handoff_failed')
            else:
                self.journal.record(i.internal_id,'observed_event',r.state.value,r.state.value)
            return True

    async def check_timeout(self):
        async with self.lock:
            if self.record.handoff==Handoff.PENDING and self.clock()-self.pending_since>self.config.handoff_timeout:
                self.record.handoff=Handoff.UNKNOWN; self._transition(CallState.UNKNOWN,'handoff_timeout')

    async def end_conversation(self,outcome):
        async with self.lock:
            r=self.record
            if not (r.withdrawn or r.dnc or r.technical_failure): r.conversation_outcome=outcome
            if r.handoff!=Handoff.VERIFIED: self._transition(CallState.ENDING,'conversation_ended')

    async def expire_bot_session(self):
        """Opt-in lab deadline. Never terminate a verified human bridge."""
        async with self.lock:
            r = self.record
            if r.handoff == Handoff.VERIFIED:
                return
            r.consent = False
            r.consent_revision += 1
            if not (r.withdrawn or r.dnc or r.technical_failure):
                r.conversation_outcome = 'DEMO_TIMEOUT'
            attempt = r.attempt_id
            if r.handoff == Handoff.PENDING:
                r.handoff = Handoff.CANCELLED
            self._transition(CallState.ENDING, 'bot_session_deadline')
        if attempt:
            try:
                await asyncio.wait_for(self.control.cancel(attempt), self.config.cleanup_timeout)
            except Exception as exc:
                self.cancel_errors.append(type(exc).__name__)


async def cleanup_resources(record,resources,timeout=1.0):
    """Independent, bounded attempts. Call state and verified outcome are untouched."""
    results={}
    async def one(name,close):
        try:
            async with asyncio.timeout(timeout): await close()
            results[name]='completed'
        except asyncio.CancelledError: results[name]='cancelled'
        except Exception as exc: results[name]=type(exc).__name__
    tasks=[asyncio.create_task(one(name,close)) for name,close in resources.items()]
    try: await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        record.cleanup=Cleanup.COMPLETED if len(results)==len(resources) and all(v=='completed' for v in results.values()) else Cleanup.FAILED
    return results
