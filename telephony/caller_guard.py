"""Caller-owned retained PCM monitor for synthetic SIP lab calls only."""
import asyncio
import audioop
import math
from voicebot.config import STTConfig
from voicebot.stt import create_deepgram_client
from voicebot.turn_completion import is_immediate_stop_or_optout


class CallerGuard:
    def __init__(self,endpoint,key,ticket,rpc,*,factory=create_deepgram_client):
        self.endpoint,self.ticket,self.rpc=endpoint,ticket,rpc
        self.queue=asyncio.Queue(maxsize=50)
        self.task=None;self.events=[];self.failure=None;self.rate_state=None
        self.client=factory(key,STTConfig(provider='deepgram',model='nova-3',sample_rate=16000,strict_deepgram=True),self.result,self.error)

    async def error(self,message):
        self.failure='guard_provider_failure'
        await self.endpoint.hangup()

    async def result(self,result):
        if not result.is_final or not result.meaningful or not math.isfinite(result.confidence or 0) or not .45<=(result.confidence or 0)<=1:
            return
        self.events=(self.events+[{'text':result.text,'confidence':result.confidence}])[-32:]
        if not is_immediate_stop_or_optout(result.text):
            return  # This observer cannot grant consent or initiate a transfer.
        try:
            status=await self.rpc({'op':'guard_status','ticket':self.ticket})
            if status.get('return_issued'):
                response=await self.rpc({'op':'guard_stop','ticket':self.ticket,'text':result.text,'confidence':result.confidence})
                if response.get('stop_required'):
                    await self.endpoint.hangup()  # Also stop if answer raced recognition.
        except Exception:
            self.failure='guard_control_failure'
            await self.endpoint.hangup()

    async def start(self):
        if not await self.client.connect(): raise RuntimeError('guard_stt_not_connected')
        async def consume():
            try:
                while True:
                    pcm=await self.queue.get()
                    converted,self.rate_state=audioop.ratecv(pcm,2,1,8000,16000,self.rate_state)
                    await self.client.send_audio(converted)
            except asyncio.CancelledError:
                raise
            except Exception:
                await self.error('guard_send_failed')
        self.task=asyncio.create_task(consume())
        async def feed(pcm):
            try: self.queue.put_nowait(pcm)
            except asyncio.QueueFull:
                self.failure='guard_audio_backpressure'
                await self.endpoint.hangup()
        self.endpoint.on_pcm=feed

    async def close(self):
        self.endpoint.on_pcm=None
        if self.task:
            self.task.cancel(); await asyncio.gather(self.task,return_exceptions=True)
        await asyncio.wait_for(self.client.close(),5)
