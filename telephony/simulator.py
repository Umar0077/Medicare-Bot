"""Deterministic local runner: real conversation/VAD/cache, fake cloud providers."""
import asyncio
import io
import time
import tracemalloc
import wave
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
import numpy as np
from voicebot.config import CampaignConfig,CampaignStore,STTConfig,TTSConfig,VoiceProfile
from voicebot.models import CustomerIntent
from voicebot.monitoring import MetricsCollector
from voicebot.session import ConversationSession,SessionServices
from voicebot.state_machine import ConversationEngine
from voicebot.stt import STTResult,DeepgramHandshakeDiagnostics
from voicebot.smart_mic import SmartMicrophone
from voicebot.tts import TTSProvider,TTSManager
from voicebot.turn_completion import is_immediate_stop_or_optout
from .config import SimulationConfig
from .models import CallIdentity,CallRecord,CallEvent
from .capacity import Capacity
from .registry import CallRegistry
from .call_control import SimulatedCallControl,SimulatedDispositionRecorder
from .journal import SyntheticJournal
from .lifecycle import CallLifecycle,cleanup_resources
from .session import SimulationTransport
from .audiosocket import encode,Frame
from .playout import VirtualClock
from .monitoring import process_memory
from .target import SIMULATED_AGENT_ROSTER
from .vicidial import SimulatedRemoteAgentControl
from .diagnostics import SimulationFailure,SimulationTimeout,failure_report
from .monitoring import redact
from .preflight import validate_required_assets


class SyntheticSTT:
    """Scripted STT callback contract; deliberately makes no acoustic accuracy claim."""
    def __init__(self,key,config,on_result,on_error,*,transport):
        self._config=config; self.result=on_result; self.error=on_error; self.transport=transport
        self.connected=False; self.audio_bytes_sent=0; self.finalizations=0
        self.last_diagnostics=DeepgramHandshakeDiagnostics(connected=True,request_id='synthetic',http_status=101)
    async def connect(self): self.connected=True; return True
    async def close(self): self.connected=False
    async def send_audio(self,data,*args): self.audio_bytes_sent+=len(data)
    async def finalize(self): self.finalizations+=1
    def reset_turn_buffers(self): pass
    async def emit(self,text,confidence=1.,ambiguous=False,failed=False):
        if failed or ambiguous or not .45<=confidence<=1.:
            await self.transport.submit_transcript(text,confidence,ambiguous=ambiguous,failed=failed); return
        if is_immediate_stop_or_optout(text):
            # This observation path remains alive during an announcement and after
            # the engine reaches TRANSFER_READY; it cannot positively confirm consent.
            await self.transport.submit_transcript(text,confidence); return
        await self.result(STTResult(text=text,is_final=True,speech_final=True,meaningful=True,
                                   confidence=confidence,speech_end_mono=time.monotonic(),utterance_duration_ms=100))


class FixtureTTSProvider(TTSProvider):
    async def synthesize(self,text,**kwargs):
        # Deliberately not an audible rendering of text: deterministic output fixture.
        values=(np.sin(np.arange(1600)*2*np.pi*440/16000)*1200).astype('<i2')
        out=io.BytesIO()
        with wave.open(out,'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(values.tobytes())
        await asyncio.sleep(0)
        return out.getvalue(),.1


class SyntheticTTSManager(TTSManager):
    """Use the real cache/profile/sanitization implementation with a fake provider."""
    def __init__(self):
        profile=VoiceProfile(profile_id='default_synthetic',label='Synthetic fixture',provider='edge_tts',voice_id='en-US-EmmaNeural')
        super().__init__(TTSConfig(),{'default_synthetic':profile},edge_provider=FixtureTTSProvider())
    async def synthesize(self,*args,**kwargs):
        result=await super().synthesize(*args,**kwargs)
        return replace(result,content_type='audio/wav',provider_used='synthetic_fixture',voice_id_used='SIM_TONE')
    async def synthesize_incremental(self,*args,**kwargs): yield await self.synthesize(*args,**kwargs)


def services_for(transport):
    cfg=CampaignConfig(stt=STTConfig(deepgram_api_key='synthetic',strict_deepgram=True))
    store=CampaignStore(cfg); tts=SyntheticTTSManager(); clients=[]; metrics=MetricsCollector()
    def factory(*args,**kwargs):
        client=SyntheticSTT(*args,**kwargs,transport=transport);clients.append(client);return client
    async def prewarm(*args,**kwargs): pass
    # Strict fake STT means no fallback model or credentials need to be loaded.
    vosk=SimpleNamespace(model=None,model_name='unavailable')
    def microphone(*args,**kwargs):
        transport.microphone_initialization['started']=True
        try:
            result=SmartMicrophone(*args,**kwargs)
        except Exception as exc:
            transport.microphone_initialization['error']=redact(f'{type(exc).__name__}: {exc}')
            raise
        transport.microphone_initialization['completed']=True
        return result
    services=SessionServices(store.get,ConversationEngine(),tts,metrics,vosk,factory,microphone,prewarm)
    return services,clients


async def run_one(config,registry,*,scenario='optout',bot_first=True,transport_factory=SimulationTransport):
    if scenario not in ('optout','handoff','refusal'): raise ValueError('Unknown synthetic scenario')
    validate_required_assets()
    identity=CallIdentity(); owner=None
    if registry.roster is not None: identity,owner=registry.allocate(identity)
    record=CallRecord(identity)
    journal=SyntheticJournal(max_events=config.max_events); control=SimulatedRemoteAgentControl(identity,registry)
    lifecycle=CallLifecycle(record,control,journal,config)
    transport=transport_factory(identity,owner,registry,lifecycle,config,clock=VirtualClock(),bot_first=bot_first)
    try: services,clients=services_for(transport); session=ConversationSession(services)
    except BaseException:
        if owner is not None: registry.release(identity.internal_id,owner)
        raise
    if owner is None: owner=registry.expect(identity)
    transport.owner=owner
    task=None; cleanup={}; started=time.perf_counter()
    async def wait(predicate,stage):
        try:
            async with asyncio.timeout(config.initialization_timeout+3):
                while not predicate():
                    if transport.microphone_initialization['error']:
                        raise SimulationFailure(failure_report(transport,stage,'microphone_initialization_failed',task))
                    if record.technical_failure:
                        raise SimulationFailure(failure_report(transport,stage,'technical_failure',task))
                    if task and task.done():
                        task.result()
                        raise SimulationFailure(failure_report(transport,stage,'session_ended_before_expected_event',task))
                    await asyncio.sleep(.005)
        except TimeoutError as exc:
            raise SimulationTimeout(failure_report(transport,stage,'deadline_expired',task)) from exc
    try:
        await transport.feed_media(encode(Frame(1,identity.media_id.bytes)))
        task=asyncio.create_task(session.run(transport,str(identity.conversation_id),session_id=str(identity.conversation_id)))
        await wait(lambda:clients and clients[-1].connected,'stt_connected')
        count=0
        if bot_first:
            await wait(lambda:transport.turn_completed(1),'first_playout');count=1
        else:
            await transport.submit_transcript('Hello');await wait(lambda:transport.turn_completed(1),'first_playout');count=1
        # Include a real framed narrowband input burst through the resampler and
        # stable neural microphone. It is silence, so cannot create consent.
        kind=0x10 if config.sample_rate==8000 else 0x12
        for _ in range(5): await transport.feed_media(encode(Frame(kind,bytes(config.sample_rate//50*2))))
        script=['Please do not call me again'] if scenario=='optout' else ["I'm doing well",'Yes','Both Part A and Part B','I am seventy four years old','Yes']
        if scenario=='refusal': script=["I'm doing well",'No']
        for phrase in script:
            await transport.submit_transcript(phrase)
            # Drain completion precedes delivery of the completion input to the core.
            # Also wait for listening so the next script line cannot cancel a
            # speak task still unwinding after acknowledgment consumption.
            count+=1; await wait(lambda:transport.turn_completed(count),'response_playout')
        await asyncio.wait_for(task,config.initialization_timeout+3)
        if scenario=='handoff':
            await lifecycle.observe(CallEvent(uuid4(),identity.internal_id,'handoff_complete',time.monotonic(),
                                    identity.pbx,identity.channel,agent=config.closer_agent,route=config.closer,
                                    attempt_id=record.attempt_id,answered=True,caller_connected=True))
        disposition=SimulatedDispositionRecorder(); await disposition.synchronize(record)
    finally:
        async def close_conversation():
            if task and not task.done():task.cancel()
            if task:await asyncio.gather(task,return_exceptions=True)
        async def release_registry():registry.release(identity.internal_id,owner)
        resources={'conversation':close_conversation,'tts':services.tts_manager.close,'media':transport.close,
                   'decoder':transport.decoder.close,'input_resampler':transport.input_resampler.close,
                   'output_resampler':transport.output_resampler.close,'input_framer':transport.input_framer.close,
                   'output_framer':transport.output_framer.close,'playout':transport.playout.close,
                   'control':control.close}
        resources.update({f'stt_{n}':c.close for n,c in enumerate(clients)})
        cleanup=await cleanup_resources(record,resources,config.cleanup_timeout)
        async def audit_cleanup():
            journal.record(identity.internal_id,'resources_cleaned',record.state.value,record.state.value,
                           cleanup=record.cleanup.value)
        # Release registry after media queues, so global accounting is not erased early.
        cleanup.update(await cleanup_resources(record,{'registry':release_registry,'cleanup_journal':audit_cleanup},config.cleanup_timeout))
        cleanup.update(await cleanup_resources(record,{'journal':journal.close},config.cleanup_timeout))
        from .models import Cleanup
        record.cleanup=Cleanup.COMPLETED if all(v=='completed' for v in cleanup.values()) else Cleanup.FAILED
    result=transport.snapshot();result.update(cleanup_results=cleanup,elapsed_ms=(time.perf_counter()-started)*1000,
                     conversation_outcome=record.conversation_outcome,disposition=record.disposition,
                     stt_audio_bytes=sum(c.audio_bytes_sent for c in clients),tts_cache_entries=services.tts_manager.cache_size)
    return result


async def run_simulation(count=1,scenario='optout',config=None):
    config=config or SimulationConfig()
    if count<1 or count>config.max_sessions:raise ValueError('Requested sessions exceed configured capacity')
    validate_required_assets()
    capacity=Capacity(config)
    # Explicit synthetic availability only; no claim about the real inventory.
    registry=CallRegistry(capacity,agent_roster=SIMULATED_AGENT_ROSTER,available_agents=SIMULATED_AGENT_ROSTER[:min(config.max_sessions,49)])
    memory_before=process_memory()
    tracemalloc.start(); started=time.perf_counter(); cpu=time.process_time()
    results=await asyncio.gather(*(run_one(config,registry,scenario=scenario) for _ in range(count)),return_exceptions=True)
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    assert not registry.entries and capacity.snapshot()==dict(active=0,pending=0,providers=0,queued=0)
    for result in results:
        if isinstance(result,BaseException): raise result
    return {'mode':'simulation','scenario':scenario,'sessions':count,'results':results,
            'wall_ms':(time.perf_counter()-started)*1000,'cpu_ms':(time.process_time()-cpu)*1000,
            'python_traced_peak_bytes':peak,'capacity_after_cleanup':capacity.snapshot(),
            'memory_before':memory_before,'memory_after':process_memory(),
            'peak_active_sessions':capacity.peak_active,'peak_global_queued_frames':capacity.peak_queued,
            'production_capacity_claim':False,'external_connections':False}
