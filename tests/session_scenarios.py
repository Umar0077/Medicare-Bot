"""Synthetic scripts used against the pre-extraction endpoint and both transports."""
import asyncio
import hashlib
import json
from contextlib import ExitStack
from unittest.mock import patch

import main
import test_phase8_realtime as realtime
import test_phase9_microphone as microphone
from voicebot.config import CampaignConfig, CampaignStore, STTConfig
from voicebot.monitoring import MetricsCollector
from voicebot.session import ConversationSession, SessionServices
from voicebot.session_ports import SessionInput
from voicebot.smart_mic import SmartMicrophone
from voicebot.state_machine import ConversationEngine


class MemoryTransport:
    """No ASGI, socket, or JSON serialization on the input/output boundary."""
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.events = []
        self.opened = self.closed = False

    async def open(self): self.opened = True
    async def close(self): self.closed = True
    async def receive(self): return await self.incoming.get()
    async def send_event(self, payload): self.events.append(payload)
    async def send_audio(self, data): self.events.append({"type":"audio", "data":data})


async def collect_protocol(mode, endpoint=None):
    """endpoint=None exercises the shared session without importing a browser adapter."""
    cfg = CampaignConfig(stt=STTConfig(deepgram_api_key="synthetic", strict_deepgram=True))
    store = CampaignStore(cfg); engine = ConversationEngine(); tts = realtime.FakeTTS()
    tts.delay = .005
    metrics = MetricsCollector()
    clients = []
    def factory(*args, **kwargs):
        client = realtime.FakeDG(*args, **kwargs); clients.append(client); return client
    def mic_factory(*args): return SmartMicrophone(vad=microphone.FixedVAD())
    async def prewarm(*args): pass
    services = SessionServices(store.get, engine, tts, metrics, main.vosk_manager,
                               factory, mic_factory, prewarm)
    wire = realtime.Socket() if endpoint else MemoryTransport()
    async def send(value):
        if endpoint:
            await wire.incoming.put({"bytes":value} if isinstance(value, bytes) else
                                    {"text":json.dumps(value) if isinstance(value, dict) else value})
        else:
            await wire.incoming.put(SessionInput("audio",audio=value) if isinstance(value,bytes)
                                    else SessionInput("text",text=json.dumps(value) if isinstance(value,dict) else value))
    with ExitStack() as stack:
        if endpoint:
            for name, value in {"campaign_store":store,"engine":engine,"tts_manager":tts,
                                "metrics":metrics,"create_deepgram_client":factory,
                                "SmartMicrophone":mic_factory,"_precache_static_phrases":prewarm}.items():
                stack.enter_context(patch.object(main,name,value))
        session = ConversationSession(services)
        task = asyncio.create_task(endpoint(wire,"parity") if endpoint else session.run(wire,"parity"))
        async def wait(predicate):
            async with asyncio.timeout(3):
                while not predicate():
                    if task.done():
                        task.result()
                        raise AssertionError("Session ended before expected event")
                    await asyncio.sleep(.005)
        def audio_ends(): return [e for e in wire.events if e.get("action")=="audio_end"]
        async def finish_audio(count):
            await wait(lambda:len(audio_ends())>=count)
            await send({"type":"playback_done","generation_id":audio_ends()[-1]["generation_id"]})
            await asyncio.sleep(.04)
        try:
            await wait(lambda:clients and clients[-1].connected)
            await send({"type":"config","initiationMode":mode,"sampleRate":16000})
            if mode == "bot_first":
                await send({"type":"smart_mic","enabled":True,"reset":True})
                ready={"type":"startup_ready","sessionEpoch":0,"microphoneReady":True,"playbackReady":True}
                await send(ready); await send(bytes(4096))
                await finish_audio(1)
                await send(ready); await send(ready)
                await send({"type":"control","action":"reset"})
                await asyncio.sleep(.05)
                await send(ready); await send(bytes(4096))
                await asyncio.sleep(.05)
                assert len(audio_ends())==1, "Stale readiness repeated introduction"
                await send(dict(ready,sessionEpoch=1)); await finish_audio(2)
            else:
                await send("Hello"); await finish_audio(1)
            await send("Please do not call me again")
            await finish_audio(3 if mode == "bot_first" else 2)
            await wait(lambda:any(e.get("type")=="meta" and e.get("signal")=="[DROP]" for e in wire.events))
            await asyncio.wait_for(task,3)
            assert metrics.active_sessions==0
            assert all(not c.connected for c in clients)
            if not endpoint:
                assert wire.closed
                try: await session.run(MemoryTransport(),"second")
                except RuntimeError: pass
                else: raise AssertionError("Session reused")
        finally:
            if not task.done(): task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        # Compare wire content and schema, excluding clock-dependent values and
        # repeated asynchronous state refreshes. Audio is compared byte-for-byte by hash.
        selected=[]; state_shapes=set(); final_state={}
        fields=("state","session_epoch","initiation_mode","introduction_started",
                "selected_voice_profile","speech_rate","confirmed_fields","final_outcome")
        for event in wire.events:
            kind=event.get("type")
            if kind=="state":
                state_shapes.add(tuple(sorted(event)))
                final_state={k:event[k] for k in fields if k in event}
            elif kind=="audio":
                selected.append({"type":"audio","sha256":hashlib.sha256(event["data"]).hexdigest()})
            elif kind in {"transcript","ctrl","meta","speech_review","error"}:
                selected.append({k:v for k,v in event.items() if k not in {"latency_ms","speech_end_browser_ms"}})
        return {"events":selected,"state_schemas":[list(s) for s in sorted(state_shapes)],"final_state":final_state}
