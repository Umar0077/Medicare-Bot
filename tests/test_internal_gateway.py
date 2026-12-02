import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from uuid import UUID, uuid4
from telephony.audiosocket import Frame, encode, AudioSocketParser
from telephony.internal_gateway import PersistentGateway, provider_services
from telephony.simulator import services_for
from telephony.audio import PCMResampler, encode_pcm
import numpy as np


class PersistentGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.instances = []
        def factory(transport):
            services, clients = services_for(transport)
            self.instances.append((transport, services, clients))
            return services, clients
        self.gateway = PersistentGateway(factory, port=0)
        await self.gateway.start()
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        await self.gateway.close()
        self.assertFalse(self.gateway.active)
        self.assertFalse(self.gateway.registry.entries)
        self.assertFalse(any(self.gateway.capacity.snapshot().values()))

    async def wait(self, condition):
        async with asyncio.timeout(6):
            while not condition():
                await asyncio.sleep(.01)

    async def connect(self, uid):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.gateway.port)
        self.writers.append(writer)
        writer.write(encode(Frame(1, UUID(uid).bytes)))
        await writer.drain()
        return reader, writer

    async def test_successive_real_sessions_without_scripted_dialogue(self):
        for _ in range(2):
            ticket = self.gateway.admit(synthetic_only=True)
            reader, writer = await self.connect(ticket['uuid'])
            parser = AudioSocketParser(require_handshake=False)
            async with asyncio.timeout(6):
                while True:
                    data = await reader.read(4096)
                    self.assertTrue(data)
                    if any(frame.kind == 0x10 for frame in parser.feed(data)):
                        break
            writer.close()
            await writer.wait_closed()
            await self.wait(lambda: not self.gateway.active)
        self.assertEqual(self.gateway.accepted, 2)
        self.assertEqual(self.gateway.completed, 2)
        self.assertTrue(self.gateway.health()['ready'])
        self.assertEqual(self.gateway.errors, 0, self.gateway.health())

    async def test_replay_cannot_release_active_owner(self):
        ticket = self.gateway.admit(synthetic_only=True, mode='user_first')
        _, first = await self.connect(ticket['uuid'])
        await self.wait(lambda: self.gateway.accepted == 1)
        reader, _ = await self.connect(ticket['uuid'])
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b'')
        self.assertEqual(len(self.gateway.active), 1)
        self.assertEqual(self.gateway.rejected, 1)
        first.close()

    async def test_user_first_acoustic_input_reaches_stt_then_playback(self):
        ticket = self.gateway.admit(synthetic_only=True, mode='user_first')
        reader, writer = await self.connect(ticket['uuid'])
        await self.wait(lambda: self.instances and self.instances[0][2] and self.instances[0][0].models_ready)
        transport, _, clients = self.instances[0]
        self.assertEqual(transport.output_frames, 0)
        speech = np.load(Path(__file__).parent/'fixtures/phase9_hello.npy')
        audio = encode_pcm(np.concatenate((np.zeros(8000), speech, np.zeros(8000)))*32768)
        resampler = PCMResampler(16000, 8000)
        for offset in range(0, len(audio), 640):
            writer.write(encode(Frame(0x10, resampler.process(audio[offset:offset+640]))))
            await writer.drain()
            await asyncio.sleep(.02)
        await self.wait(lambda: clients[0].audio_bytes_sent > 0)
        # Only the provider response is mocked; the incoming PCM/VAD path is real.
        await clients[0].emit('Hello')
        self.assertTrue(await asyncio.wait_for(reader.read(4096), 6))
        self.assertGreater(transport.input_frames, 0)
        await resampler.close()

    async def test_expired_unknown_and_overcapacity_admissions(self):
        with self.assertRaises(ValueError):
            self.gateway.admit()
        ticket = self.gateway.admit(synthetic_only=True)
        self.gateway.admit(synthetic_only=True)
        with self.assertRaises(ValueError):
            self.gateway.admit(synthetic_only=True)
        self.gateway.clock = lambda: 1e20
        for uid in (ticket['uuid'], str(uuid4())):
            reader, _ = await self.connect(uid)
            self.assertEqual(await asyncio.wait_for(reader.read(), 3), b'')
        self.assertEqual(self.gateway.accepted, 0)
        self.assertEqual(self.gateway.rejected, 2)

    async def test_setup_failure_releases_admission_and_keeps_listener(self):
        def broken(_):
            raise RuntimeError('synthetic_setup_failure')
        self.gateway.factory = broken
        ticket = self.gateway.admit(synthetic_only=True)
        reader, _ = await self.connect(ticket['uuid'])
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b'')
        await self.wait(lambda: not self.gateway.active)
        self.assertEqual(self.gateway.errors, 1)
        self.assertTrue(self.gateway.health()['ready'])

    async def test_provider_error_is_reported_without_exposing_message(self):
        ticket = self.gateway.admit(synthetic_only=True, mode='user_first')
        _, writer = await self.connect(ticket['uuid'])
        await self.wait(lambda: bool(self.instances))
        await self.instances[0][0].send_event({'type': 'error', 'message': 'SYNTHETIC_PRIVATE_DIAGNOSTIC'})
        writer.close()
        await self.wait(lambda: not self.gateway.active)
        health = self.gateway.health()
        self.assertEqual(health['errors'], 1)
        self.assertEqual(health['last_error_type'], 'SessionReportedError')
        self.assertNotIn('SYNTHETIC_PRIVATE_DIAGNOSTIC', json.dumps(health))

    async def test_duration_bound_and_shutdown_revoke_pending(self):
        self.gateway.duration = .15
        ticket = self.gateway.admit(synthetic_only=True, mode='user_first')
        await self.connect(ticket['uuid'])
        await self.wait(lambda: self.gateway.errors == 1 and not self.gateway.active)
        self.gateway.admit(synthetic_only=True)
        await self.gateway.close()
        self.assertFalse(self.gateway.tickets)
        self.assertFalse(self.gateway.health()['ready'])

    async def test_protected_ports_and_occupied_port_fail_closed(self):
        for port in (8380, 9021, 9022, 9023):
            with self.assertRaises(ValueError):
                PersistentGateway(services_for, port=port)
        other = PersistentGateway(services_for, port=self.gateway.port)
        with self.assertRaises(OSError):
            await other.start()

    @unittest.skipUnless(os.name == 'posix', 'Linux private UNIX control socket')
    async def test_private_control_health_admission_and_revoke(self):
        await self.gateway.close()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'control.sock'
            self.gateway = PersistentGateway(services_for, port=0)
            await self.gateway.start(path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            async def request(value):
                reader, writer = await asyncio.open_unix_connection(str(path))
                writer.write(json.dumps(value).encode()+b'\n')
                await writer.drain()
                result = json.loads(await reader.readline())
                writer.close()
                await writer.wait_closed()
                return result
            self.assertTrue((await request({'op': 'health'}))['ready'])
            self.assertIn('error', await request({'op': 'admit'}))
            ticket = await request({'op': 'admit', 'synthetic_only': True})
            self.assertEqual(len(self.gateway.tickets), 1)
            self.assertTrue((await request({'op': 'revoke', 'uuid': ticket['uuid']}))['revoked'])
            self.assertFalse(self.gateway.tickets)
            active = await request({'op': 'admit', 'synthetic_only': True, 'mode': 'user_first'})
            await self.connect(active['uuid'])
            await self.wait(lambda: self.gateway.accepted == 1)
            for _ in range(2):
                self.assertTrue((await request({'op': 'revoke', 'uuid': active['uuid']}))['revoked'])
            await self.wait(lambda: not self.gateway.active)
            self.assertFalse(any(self.gateway.capacity.snapshot().values()))
            await self.gateway.close()
            self.assertFalse(path.exists())

    async def test_provider_settings_preserved_without_network_start(self):
        services, clients = provider_services('synthetic-key')(None)
        try:
            cfg = services.get_campaign()
            self.assertEqual(cfg.stt.model, 'nova-3')
            self.assertTrue(cfg.stt.strict_deepgram)
            self.assertEqual(cfg.tts.voice_id, 'en-US-EmmaNeural')
            self.assertEqual(cfg.tts.speaking_rate, '+20%')
            self.assertFalse(clients)
            self.assertFalse(cfg.llm.api_key)
        finally:
            await services.tts_manager.close()
