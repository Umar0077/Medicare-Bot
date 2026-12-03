"""Synthetic telephone media transport for the real shared ConversationSession."""
import asyncio
import time
from collections import deque
from uuid import uuid4
from voicebot.session_ports import SessionInput
from voicebot.turn_completion import is_immediate_stop_or_optout
from voicebot.nlu import detect_global_intent
from voicebot.models import CustomerIntent
from .audiosocket import AudioSocketParser,Frame,ProtocolError
from .audio import PCMResampler,PCMFramer,SpeechDecoder,EncodedSpeech,AudioError
from .playout import Playout
from .models import CallEvent,CallState
from .monitoring import TelephonyMetrics,redact


class SimulationTransport:
    def __init__(self,identity,owner,registry,lifecycle,config,*,clock=None,bot_first=True):
        self.identity=identity; self.owner=owner; self.registry=registry; self.lifecycle=lifecycle; self.config=config
        self.parser=AudioSocketParser(config.max_frame_bytes); self.handshake=asyncio.Event()
        self.incoming=asyncio.Queue(maxsize=config.max_buffer_ms//config.frame_ms+16)
        self.events=deque(maxlen=config.max_events); self.dispatched=deque(maxlen=config.max_events)
        self.input_resampler=PCMResampler(config.sample_rate,16000)
        self.input_framer=PCMFramer(512,config.max_buffer_ms*32)
        self.output_resampler=PCMResampler(16000,config.sample_rate)
        self.output_framer=PCMFramer(config.sample_rate*config.frame_ms//1000,config.max_buffer_ms*config.sample_rate//500)
        self.decoder=SpeechDecoder(); self.metrics=TelephonyMetrics()
        self.playout=Playout(config,registry.capacity,self._dispatch,clock)
        self.opened=False; self.closed=False; self.epoch=0; self.bot_first=bot_first
        self.input_frames=0; self.output_frames=0; self.stage='SESSION_INITIALIZED'; self.drain_tasks=set()
        self.models_ready=False; self.providers_ready=False; self.transcript_rejections=0
        self.speech_generations=set()
        self.ended_generation=None
        self.microphone_initialization={'started':False,'completed':False,'error':None}
        self.decoded_segments=self.decoded_pcm_bytes=self.decode_failures=0
        self.generation_changes=self.audio_end_events=0
        self.completion_enqueued=self.completion_received=0
        self.listening_generation=None

    def turn_completed(self, count):
        # The core may consume an acknowledgment before speak_text has unwound.
        # Scripted input must also wait for its real listening transition.
        return (self.completion_received>=count and self.ended_generation is not None
                and self.listening_generation==self.ended_generation)

    async def _put(self,message):
        if self.closed: return
        budgeted=message.kind=='audio'
        if budgeted: self.registry.capacity.acquire_frame()
        try: await asyncio.wait_for(self.incoming.put(message),self.config.initialization_timeout)
        except BaseException:
            if budgeted: self.registry.capacity.release_frame()
            raise

    async def open(self):
        await asyncio.wait_for(self.handshake.wait(),self.config.initialization_timeout)
        self.registry.connect(self.identity.media_id,self.owner)
        await self.lifecycle.prepare(); self.opened=True; self.playout.start()
        await self._put(SessionInput('command',command={'type':'config','initiationMode':'bot_first' if self.bot_first else 'user_first','sampleRate':16000,
            'interactionMode':'full_duplex' if getattr(self, 'caller_only_audio', False) else 'turn_taking'}))
        await self._put(SessionInput('command',command={'type':'smart_mic','enabled':True,'reset':True}))
        # Input/output paths are initialized. Core separately requires a working
        # microphone worker and STT. No browser microphone/playback event is forged.
        await self._put(SessionInput('media_ready',epoch=self.epoch,input_ready=True,output_ready=True))
        await self._put(SessionInput('audio',audio=bytes(1024)))

    async def receive(self):
        try: message=await asyncio.wait_for(self.incoming.get(),self.config.idle_timeout)
        except TimeoutError:
            await self.lifecycle.technical_failure('idle_timeout'); return SessionInput('disconnect')
        if message.kind=='audio': self.registry.capacity.release_frame()
        if message.kind=='playout_complete':self.completion_received+=1
        if self.opened: self.registry.touch(self.identity.internal_id,self.owner)
        return message

    async def feed_media(self,data):
        try:
            for frame in self.parser.feed(data):
                if frame.kind==1:
                    if self.parser.uuid!=self.identity.media_id: raise ProtocolError('unexpected_uuid')
                    self.handshake.set()
                elif frame.sample_rate:
                    if frame.sample_rate!=self.config.sample_rate: raise ProtocolError('unexpected_sample_rate')
                    start=time.perf_counter(); pcm=self.input_resampler.process(frame.payload)
                    for block in self.input_framer.push(pcm):
                        await self._put(SessionInput('audio',audio=block)); self.input_frames+=1
                    self.metrics.processing_ms.append((time.perf_counter()-start)*1000)
                elif frame.kind==0: await self.media_eof()
                elif frame.kind==255: raise ProtocolError('media_error_frame')
                # DTMF is parsed, but never interpreted as consent or a destination.
        except Exception as exc:
            self.metrics.error(type(exc).__name__); await self.lifecycle.technical_failure('media_protocol_error'); raise

    async def media_eof(self):
        try: self.parser.eof()
        except ProtocolError:
            await self.lifecycle.technical_failure('truncated_media')
            await self._put(SessionInput('disconnect'))
            raise
        await self.lifecycle.observe(CallEvent(uuid4(),self.identity.internal_id,'transport_eof',time.monotonic(),self.identity.pbx,self.identity.channel))
        await self._put(SessionInput('disconnect'))

    async def submit_transcript(self,text,confidence=1.,*,ambiguous=False,failed=False):
        """Explicit synthetic/provider observation; no guessed speaker or positive fallback."""
        if failed or ambiguous or not .45<=confidence<=1.:
            self.transcript_rejections+=1
            if failed: self.metrics.error('transcription_failure')
            return False
        if is_immediate_stop_or_optout(text):
            cancelled_generation=self.playout.generation+1
            await self.lifecycle.withdraw(dnc=detect_global_intent(text)==CustomerIntent.DO_NOT_CALL)
            # An integration withdrawal hook may already invalidate this audio.
            # Do not outrun the shared session's next acknowledgment generation.
            self.playout.cancel(cancelled_generation)
            # Discard pending speech/control inputs so withdrawal wins queue races.
            while not self.incoming.empty():
                old=self.incoming.get_nowait()
                if old.kind=='audio': self.registry.capacity.release_frame()
        await self._put(SessionInput('transcript',text=text,confidence=confidence))
        return True

    async def send_event(self,payload):
        if payload.get('type')=='error': payload={**payload,'message':redact(payload.get('message',''))}
        self.events.append(payload)
        if payload.get('type')=='state':
            self.stage=payload.get('state',self.stage); self.epoch=payload.get('session_epoch',self.epoch)
            self.providers_ready=str(payload.get('stt_conn_status','')).startswith('Connected')
            microphone=payload.get('smart_microphone',{})
            if microphone:self.models_ready=not bool(microphone.get('error'))
        elif payload.get('type')=='smart_mic':
            self.models_ready=not bool(payload.get('error'))
        if (self.opened and self.providers_ready and self.models_ready
                and self.lifecycle.record.state==CallState.PREPARING): await self.lifecycle.ready()
        action=payload.get('action')
        if action=='listening': self.listening_generation=self.playout.generation
        if action in {'generation','stop_playback'}:
            self.listening_generation=None
            self.generation_changes+=1
            generation=payload['generation_id']
            if generation>=self.playout.generation:
                self.playout.cancel(generation)
                self.speech_generations.intersection_update({generation})
                for task in list(self.drain_tasks): task.cancel()
                self.output_resampler=PCMResampler(16000,self.config.sample_rate)
                self.output_framer=PCMFramer(self.config.sample_rate*self.config.frame_ms//1000,self.config.max_buffer_ms*self.config.sample_rate//500)
        elif action=='audio_end':
            self.audio_end_events+=1
            generation=payload['generation_id']
            if generation==self.playout.generation:
                if self.ended_generation==generation: return
                if generation not in self.speech_generations:
                    await self.lifecycle.technical_failure('empty_synthesis')
                    await self._put(SessionInput('disconnect'))
                    return
                self.ended_generation=generation
                for frame in self.output_framer.finish(): await self.playout.enqueue(generation,frame)
                task=asyncio.create_task(self._drain(generation));self.drain_tasks.add(task);task.add_done_callback(self.drain_tasks.discard)
        if payload.get('type')=='meta':
            outcome=payload.get('final_outcome')
            if not (self.lifecycle.record.withdrawn or self.lifecycle.record.dnc or self.lifecycle.record.technical_failure):
                self.lifecycle.record.conversation_outcome=outcome
            if payload.get('signal')=='[TRANSFER]':
                await self.lifecycle.consent(True)
                await self.lifecycle.request_handoff(outcome)
            elif outcome=='DO_NOT_CALL': await self.lifecycle.withdraw(dnc=True)
            elif payload.get('signal')=='[DROP]': await self.lifecycle.end_conversation(outcome)

    async def _drain(self,generation):
        try:
            if await self.playout.drain(generation):
                await self._put(SessionInput('playout_complete',generation_id=generation))
                self.completion_enqueued+=1
        except asyncio.CancelledError: raise
        except Exception:
            await self.lifecycle.technical_failure('playout_failure'); await self._put(SessionInput('disconnect'))

    async def send_audio(self,data):
        raise AudioError('explicit_synthesis_metadata_required')

    async def send_encoded_audio(self,data,*,content_type,provider,voice,generation_id):
        try:
            # Decode bounded segments outside the event loop. No decoder instance is
            # shared between calls. Only this coroutine feeds the stateful resampler.
            decoded=await asyncio.to_thread(self.decoder.decode,EncodedSpeech(data,content_type,provider,voice))
            self.decoded_segments+=1;self.decoded_pcm_bytes+=len(decoded)
            if generation_id!=self.playout.generation:return
            self.speech_generations.add(generation_id)
            for offset in range(0,len(decoded),2048):
                if generation_id!=self.playout.generation: return
                output=self.output_resampler.process(decoded[offset:offset+2048])
                for frame in self.output_framer.push(output): await self.playout.enqueue(generation_id,frame)
        except Exception:
            self.decode_failures+=1
            await self.lifecycle.technical_failure('synthesis_failure')
            await self._put(SessionInput('disconnect')); raise

    async def _dispatch(self,generation,data,when):
        self.output_frames+=1
        self.dispatched.append({'generation':generation,'bytes':len(data),'simulated_dispatch_at':when})

    async def close(self):
        if self.closed:return
        self.closed=True
        for task in list(self.drain_tasks):task.cancel()
        await asyncio.gather(*self.drain_tasks,return_exceptions=True)
        await self.playout.close()
        while not self.incoming.empty():
            msg=self.incoming.get_nowait()
            if msg.kind=='audio':self.registry.capacity.release_frame()
        self.registry.capacity.release_ai(self.identity.internal_id)
        # Registry/call ownership deliberately survives AI/media detachment.

    def snapshot(self):
        r=self.lifecycle.record
        return {'synthetic':True,'session_id':str(self.identity.internal_id),'call_state':r.state.value,
                'conversation_session_id':str(self.identity.conversation_id),'media_session_id':str(self.identity.media_id),
                'synthetic_remote_agent':self.identity.agent,
                'media_format':f'PCM16LE mono {self.config.sample_rate} Hz','conversation_stage':self.stage,
                'input_frames':self.input_frames,'output_frames':self.output_frames,
                'queue_depth':self.playout.queue.qsize(),'max_queue_depth':self.playout.max_depth,
                'max_queue_age_ms':self.playout.max_age_ms,'handoff':r.handoff.value,'termination':r.termination,
                'cleanup':r.cleanup.value,'capacity':self.registry.capacity.snapshot(),
                'audio_generated':self.playout.generated,'audio_queued':self.playout.queued,
                'audio_dispatched':self.playout.dispatched,'simulated_playback_completed':self.playout.completed,
                'caller_audibility_verified':False,**self.metrics.snapshot()}
