"""Terminal ordering over loopback AudioSocket; fake TTS/VAD, not native audibility proof."""
import asyncio
import tempfile
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID
from telephony.sip_lab import SIPLab
from telephony.simulator import services_for
from telephony.audiosocket import Frame, encode, AudioSocketParser


class TerminalPlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.instances=[];self.writer=None
        self.active=False;self.processed=0;self.hold=False;self.fail_after_chunk=False
        self.started=asyncio.Event();self.release=asyncio.Event();self.cancelled=False
        owner=self
        class Mic:
            def __init__(self,settings): self.settings=settings;self.last_voiced_mono=0
            @property
            def open(self): return owner.active
            @property
            def probability(self): return 1. if owner.active else 0.
            @property
            def state(self): return SimpleNamespace(value='SPEECH_ACTIVE' if owner.active else 'WAITING_FOR_SPEECH')
            def reset(self): pass
            def process(self,*args,**kwargs):
                owner.processed+=1
                if owner.active:self.last_voiced_mono=time.monotonic()
                return []
            def snapshot(self): return {'gate_state':self.state.value}
        def factory(transport):
            services,clients=services_for(transport)
            original=services.tts_manager.synthesize_incremental
            async def synth(*args,**kwargs):
                if self.hold:
                    self.started.set()
                    try:await self.release.wait()
                    except asyncio.CancelledError:self.cancelled=True;raise
                async for chunk in original(*args,**kwargs):
                    yield chunk
                    if self.fail_after_chunk:raise RuntimeError('synthetic_partial_tts_failure')
            services.tts_manager.synthesize_incremental=synth
            self.instances.append((transport,clients))
            return replace(services,create_microphone=Mic),clients
        self.lab=SIPLab(self.temp.name,factory,port=0,return_enabled=True)
        await self.lab.gateway.start()

    async def asyncTearDown(self):
        self.release.set()
        if self.writer:self.writer.close()
        await self.lab.close()
        self.assertFalse(self.lab.gateway.active)
        self.assertFalse(any(self.lab.gateway.capacity.snapshot().values()))
        self.temp.cleanup()

    async def wait(self,predicate):
        async with asyncio.timeout(7):
            while not predicate():await asyncio.sleep(.01)

    async def call(self):
        ticket=self.lab.enroll('SIM_TERMINAL','SIM_RA_A',mode='bot_first')['ticket']
        claim=self.lab.claim(ticket,'1700000000.1')
        self.reader,self.writer=await asyncio.open_connection('127.0.0.1',self.lab.gateway.port)
        self.writer.write(encode(Frame(1,UUID(claim['media_uuid']).bytes)));await self.writer.drain()
        self.wire=[]
        async def collect():
            parser=AudioSocketParser(require_handshake=False)
            while data:=await self.reader.read(4096):self.wire.extend(parser.feed(data))
        self.collect=asyncio.create_task(collect())
        await self.wait(lambda:self.instances and self.instances[0][0].turn_completed(1))
        return self.instances[0][0]

    async def terminal(self,text,tail=False):
        t=await self.call()
        old=t.playout.generation;count=t.completion_received;sent=t.output_frames
        self.hold=True
        await t.submit_transcript(text)
        self.assertEqual(t.playout.generation,old+1,'withdrawal must invalidate audio only once')
        await asyncio.wait_for(self.started.wait(),2)
        generation=t.playout.generation
        self.assertFalse(await t.submit_transcript(text))
        self.assertEqual(t.playout.generation,generation)
        if tail:
            self.active=True;before=self.processed
            await self.wait(lambda:self.processed>=before+2 or self.cancelled)
            self.assertFalse(self.cancelled,'residual VAD cancelled the terminal acknowledgment')
        self.release.set()
        await self.wait(lambda:not self.lab.gateway.active)
        await asyncio.wait_for(self.collect,2)
        self.assertGreater(t.output_frames,sent)
        self.assertGreater(t.completion_received,count)
        self.assertTrue(self.wire and self.wire[-1].kind==0)
        self.assertEqual(self.lab.gateway.errors,0)
        self.assertTrue(any(e.get('signal')=='[DROP]' for e in t.events))
        stages=[e['phase'] for e in t.events if e.get('type')=='terminal_response']
        self.assertEqual(stages,['prepared','completed'])
        self.assertFalse(t.lifecycle.record.consent)
        self.assertEqual(t.lifecycle.record.conversation_outcome,'DO_NOT_CALL' if 'call me' in text else 'NOT_INTERESTED')
        return t

    async def test_refusal_after_intro_drains_ack_before_protocol_end(self):
        await self.terminal('No. Thank you.')

    async def test_refusal_tail_during_synthesis_cannot_erase_ack(self):
        await self.terminal('No. Thank you.',tail=True)

    async def test_optout_tail_drains_ack_and_persists_suppression(self):
        await self.terminal('Do not call me again.',tail=True)
        self.assertTrue(self.lab.store.blocked('SIM_TERMINAL'))

    async def test_withdrawal_tail_stops_without_transfer(self):
        await self.terminal('I withdraw my consent.',tail=True)

    async def test_caller_disconnect_cancels_pending_ack_without_waiting_for_tts(self):
        t=await self.call();self.hold=True
        await t.submit_transcript('No. Thank you.')
        await asyncio.wait_for(self.started.wait(),2)
        self.writer.close();await self.writer.wait_closed()
        await asyncio.wait_for(self.collect,2)
        await self.wait(lambda:not self.lab.gateway.active)
        self.assertFalse(self.release.is_set())
        self.assertTrue(self.cancelled)
        self.assertFalse(any(e.get('type')=='meta' and e.get('signal')=='[DROP]' for e in t.events))
        self.assertFalse(any(e.get('type')=='terminal_response' and e.get('phase')=='completed' for e in t.events))

    async def test_partial_tts_failure_is_not_completed_terminal_playback(self):
        t=await self.call();self.fail_after_chunk=True
        await t.submit_transcript('No. Thank you.')
        await self.wait(lambda:not self.lab.gateway.active)
        await asyncio.wait_for(self.collect,2)
        self.assertTrue(t.reported_error)
        self.assertFalse(any(e.get('type')=='meta' and e.get('signal')=='[DROP]' for e in t.events))
        self.assertEqual([e['phase'] for e in t.events if e.get('type')=='terminal_response'],['prepared','not_completed'])

    async def test_caller_disconnect_during_ack_does_not_wait_for_completion(self):
        t=await self.call();sent=t.output_frames;completed=t.completion_received
        await t.submit_transcript('No. Thank you.')
        await self.wait(lambda:t.output_frames>sent)
        self.writer.close();await self.writer.wait_closed()
        await asyncio.wait_for(self.collect,2)
        await self.wait(lambda:not self.lab.gateway.active)
        self.assertEqual(t.completion_received,completed)
        self.assertFalse(any(e.get('type')=='meta' and e.get('signal')=='[DROP]' for e in t.events))

    async def test_dnc_upgrade_during_pending_refusal_preserves_suppression(self):
        t=await self.call();self.hold=True
        await t.submit_transcript('No. Thank you.')
        await asyncio.wait_for(self.started.wait(),2)
        self.assertTrue(await t.submit_transcript('Do not call me again.'))
        self.release.set()
        try:await self.wait(lambda:not self.lab.gateway.active)
        except TimeoutError:self.fail(str({'generation':t.playout.generation,'events':[e for e in t.events if e.get('type') in {'terminal_response','ctrl','transcript','error'}]}))
        await asyncio.wait_for(self.collect,2)
        self.assertTrue(self.lab.store.blocked('SIM_TERMINAL'))
        self.assertEqual(t.lifecycle.record.conversation_outcome,'DO_NOT_CALL')
        self.assertEqual(self.lab.gateway.errors,0)
        self.assertTrue(any(e.get('type')=='meta' and e.get('final_outcome')=='DO_NOT_CALL' for e in t.events))
