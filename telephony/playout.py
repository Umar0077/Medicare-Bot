"""Paced synthetic playout. Completion is simulated, never caller audibility."""
import asyncio
import time
from dataclasses import dataclass
from .audio import pcm16


class RealClock:
    def now(self): return time.monotonic()
    async def sleep(self,seconds): await asyncio.sleep(max(0,seconds))


class VirtualClock:
    def __init__(self): self.value=0.0
    def now(self): return self.value
    async def sleep(self,seconds): self.value+=max(0,seconds); await asyncio.sleep(0)


@dataclass(frozen=True)
class QueuedAudio:
    generation: int
    data: bytes
    queued_at: float


class Playout:
    def __init__(self,config,capacity,sink,clock=None):
        self.config=config; self.capacity=capacity; self.sink=sink; self.clock=clock or RealClock()
        self.limit=config.max_buffer_ms//config.frame_ms
        self.queue=asyncio.Queue(maxsize=self.limit); self.slots=asyncio.Semaphore(self.limit)
        self.generation=0; self.task=None; self.closed=False; self.error=None
        self.pending={}; self.generated=0; self.queued=0; self.dispatched=0; self.completed=0
        self.max_depth=0; self.max_age_ms=0.0; self.next_dispatch=0.; self.last_end={}
        self.progress=asyncio.Event()

    def start(self):
        if self.closed: raise RuntimeError('playout_closed')
        if self.task is None: self.task=asyncio.create_task(self._pump())

    def cancel(self,new_generation):
        if new_generation<self.generation: return
        self.generation=new_generation
        self.last_end={k:v for k,v in self.last_end.items() if k==new_generation}
        while not self.queue.empty():
            frame=self.queue.get_nowait(); self._release(frame)
        self.next_dispatch=self.clock.now()

    def _release(self,frame):
        self.pending[frame.generation]=self.pending.get(frame.generation,1)-1
        if self.pending[frame.generation]<=0: self.pending.pop(frame.generation,None)
        self.capacity.release_frame(); self.slots.release(); self.queue.task_done()
        self.progress.set()

    async def enqueue(self,generation,data):
        pcm16(data)
        expected=self.config.sample_rate*self.config.frame_ms//1000*2
        if len(data)!=expected: raise ValueError('playout_frame_size')
        self.generated+=1
        if self.closed or generation!=self.generation: return False
        self.start()
        await asyncio.wait_for(self.slots.acquire(),self.config.idle_timeout)
        if self.closed or generation!=self.generation:
            self.slots.release(); return False
        try: self.capacity.acquire_frame()
        except Exception: self.slots.release(); raise
        self.pending[generation]=self.pending.get(generation,0)+1
        self.queue.put_nowait(QueuedAudio(generation,data,self.clock.now())); self.queued+=1
        self.max_depth=max(self.max_depth,self.queue.qsize())
        return True

    async def _pump(self):
        try:
            while True:
                frame=await self.queue.get()
                try:
                    await self.clock.sleep(max(0,self.next_dispatch-self.clock.now()))
                    if frame.generation!=self.generation: continue
                    now=self.clock.now(); self.max_age_ms=max(self.max_age_ms,(now-frame.queued_at)*1000)
                    await self.sink(frame.generation,frame.data,now)
                    self.dispatched+=1
                    # Reschedule from actual dispatch: late wakeups never cause catch-up bursts.
                    self.next_dispatch=self.clock.now()+self.config.frame_ms/1000
                    if frame.generation==self.generation: self.last_end[frame.generation]=self.next_dispatch
                finally: self._release(frame)
        except asyncio.CancelledError: raise
        except Exception as exc:
            self.error=type(exc).__name__; self.cancel(self.generation+1)

    async def drain(self,generation):
        async with asyncio.timeout(self.config.idle_timeout):
            while self.pending.get(generation,0):
                if self.error: raise RuntimeError('playout_failure')
                self.progress.clear()
                if self.pending.get(generation,0): await self.progress.wait()
            if self.error: raise RuntimeError('playout_failure')
            await self.clock.sleep(max(0,self.last_end.get(generation,self.clock.now())-self.clock.now()))
            if generation!=self.generation or self.closed: return False
            self.completed+=1; return True

    async def close(self):
        if self.closed: return
        self.closed=True; self.cancel(self.generation+1)
        if self.task:
            self.task.cancel(); await asyncio.gather(self.task,return_exceptions=True)
        self.last_end.clear()
