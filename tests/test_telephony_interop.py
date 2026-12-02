import asyncio
import unittest
from pathlib import Path
from uuid import uuid4
import numpy as np
from telephony.interop import LoopbackWire, run_interop
from telephony.audiosocket import AudioSocketParser, Frame, encode, ProtocolError
from telephony.audio import PCMResampler, PCMFramer, encode_pcm, pcm16
from telephony.capacity import Capacity
from telephony.config import SimulationConfig
from telephony.playout import Playout
from voicebot.smart_mic import SileroVAD, SmartMicrophone, pipeline_settings


class WireTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.parser = AudioSocketParser()
        self.frames = []
        async def consume(data):
            self.frames.extend(self.parser.feed(data))
        self.wire = LoopbackWire(consume, timeout=2)

    async def asyncTearDown(self):
        await self.wire.close()
        self.assertTrue(self.wire.closed)
        self.assertTrue(all(t.done() for t in self.wire.tasks))

    async def test_fragmented_bidirectional_bytes(self):
        await self.wire.feed(encode(Frame(1, uuid4().bytes)))
        pcm = bytes(320)
        await self.wire.feed(encode(Frame(0x10, pcm))*3)
        await self.wire.send(0, pcm, 0)
        await self.wire.flush()
        self.assertEqual(len(self.frames), 4)
        self.assertEqual(self.wire.frames, 1)
        self.assertTrue(self.wire.snapshot()['payload_match'])

    async def test_malformed_media_fails_without_timeout(self):
        with self.assertRaises(ProtocolError):
            await self.wire.feed(b'\x10\x00\x01\x00')

    async def test_peer_eof_is_not_completion(self):
        await self.wire.start()
        self.wire.client.close()
        with self.assertRaises(ConnectionError):
            await self.wire.wait(lambda: False)
        self.assertEqual(self.wire.frames, 0)

    async def test_interruption_discards_unsent_audio_and_releases_budget(self):
        await self.wire.feed(encode(Frame(1, uuid4().bytes)))
        cfg = SimulationConfig()
        capacity = Capacity(cfg)
        playout = Playout(cfg, capacity, self.wire.send)
        try:
            for _ in range(20):
                await playout.enqueue(0, bytes(320))
            await self.wire.wait(lambda: self.wire.frames >= 1)
            playout.cancel(1)
            self.assertFalse(await playout.drain(0))
            await playout.enqueue(1, b'\x01\x00'*160)
            self.assertTrue(await playout.drain(1))
            await self.wire.flush()
            self.assertLess(self.wire.frames, 21)
            self.assertEqual(playout.completed, 1)
        finally:
            await playout.close()
        self.assertEqual(capacity.queued, 0)

    async def test_narrowband_speech_and_silence_through_tcp_and_real_silero(self):
        source = np.load(Path(__file__).parent/'fixtures/refinement_slow.npy')
        down = PCMResampler(16000, 8000)
        up = PCMResampler(8000, 16000)
        framer = PCMFramer(512)
        vad = SileroVAD()
        microphone = SmartMicrophone(settings=pipeline_settings('phase9'))
        events = []
        probabilities = []
        parser = AudioSocketParser()
        async def consume(data):
            for frame in parser.feed(data):
                if frame.sample_rate:
                    for block in framer.push(up.process(frame.payload)):
                        probabilities.append(vad.probability(pcm16(block).astype(np.float32)/32768))
                        events.extend(microphone.process(block))
        self.wire.consume = consume
        await self.wire.feed(encode(Frame(1, uuid4().bytes)))
        for _ in range(50):
            await self.wire.feed(encode(Frame(0x10, bytes(320))))
        self.assertLess(max(probabilities), .1)
        self.assertFalse(events)
        probabilities.clear()
        original = encode_pcm(source*32768)
        for offset in range(0, len(original), 640):
            await self.wire.feed(encode(Frame(0x10, down.process(original[offset:offset+640]))))
        self.assertGreater(max(probabilities), .7)
        for _ in range(50):
            await self.wire.feed(encode(Frame(0x10, bytes(320))))
        self.assertTrue(any(e.kind == 'start' for e in events))
        self.assertTrue(any(e.kind == 'end' for e in events))


class NativeHarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_core_refusal_optout_handoff_over_tcp(self):
        for scenario in ('refusal', 'optout', 'handoff'):
            report = await run_interop(1, scenario)
            self.assertFalse(report['native_asterisk_verified'])
            self.assertFalse(report['production_enabled'])
            self.assertTrue(all(w['closed'] and w['payload_match'] for w in report['wires']))
            self.assertEqual(report['results'][0]['handoff'], 'verified' if scenario == 'handoff' else 'not_requested')
            self.assertFalse(any(report['capacity_after_cleanup'].values()))

    async def test_concurrent_tcp_sessions(self):
        for count in (5, 10):
            report = await run_interop(count)
            self.assertEqual(len(report['wires']), count)
            self.assertTrue(all(w['output_frames'] > 0 and w['tasks_finished'] for w in report['wires']))

    async def test_invalid_capacity(self):
        for count in (0, 11):
            with self.assertRaises(ValueError):
                await run_interop(count)
