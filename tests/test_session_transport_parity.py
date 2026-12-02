"""Browser framing contract, independent of speech services and real devices."""
import asyncio
import json
import unittest
from pathlib import Path

from starlette.websockets import WebSocketDisconnect

from voicebot.browser_transport import BrowserTransport
from voicebot.session_ports import SessionInput, TransportClosed


class Wire:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.outgoing = []
        self.accepted = self.closed = False

    async def accept(self): self.accepted = True
    async def close(self): self.closed = True
    async def receive(self):
        value = await self.incoming.get()
        if isinstance(value, Exception): raise value
        return value
    async def send_text(self, value): self.outgoing.append(("text", value))
    async def send_bytes(self, value): self.outgoing.append(("bytes", value))


class BrowserTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_input_frames_keep_commands_text_and_pcm_exact(self):
        wire = Wire(); transport = BrowserTransport(wire)
        await transport.open()
        self.assertTrue(wire.accepted)
        command = '{"type":"startup_ready","sessionEpoch":3}'
        for raw, expected in [
            ({"type":"websocket.receive", "text":command, "bytes":None}, SessionInput("text", text=command)),
            ({"text":"Hello"}, SessionInput("text", text="Hello")),
            ({"text":None, "bytes":b"\x00\xff\x01\x00"}, SessionInput("audio", audio=b"\x00\xff\x01\x00")),
            ({"bytes":b""}, SessionInput("audio")),
            ({"type":"websocket.disconnect", "code":1000}, SessionInput("disconnect")),
        ]:
            await wire.incoming.put(raw)
            self.assertEqual(await transport.receive(), expected)

    async def test_output_preserves_json_binary_order_and_no_playback_ack(self):
        wire = Wire(); transport = BrowserTransport(wire)
        event = {"type":"ctrl", "action":"audio_start", "generation_id":7, "text":"Lisa—hello"}
        audio = b"ID3\x00synthetic encoded audio"
        await transport.send_event(event)
        await transport.send_audio(audio)
        await transport.send_event({"type":"ctrl", "action":"audio_end", "generation_id":7})
        self.assertEqual(wire.outgoing, [("text",json.dumps(event)), ("bytes",audio),
            ("text",json.dumps({"type":"ctrl", "action":"audio_end", "generation_id":7}))])
        self.assertTrue(wire.incoming.empty())
        await transport.close(); self.assertTrue(wire.closed)

    async def test_framework_disconnect_becomes_transport_closed(self):
        wire = Wire(); await wire.incoming.put(WebSocketDisconnect(1001))
        with self.assertRaises(TransportClosed): await BrowserTransport(wire).receive()

    async def test_unrelated_frame_does_not_invent_a_user_turn(self):
        wire = Wire(); await wire.incoming.put({"type":"ignored"})
        await wire.incoming.put({"text":"No"})
        self.assertEqual(await BrowserTransport(wire).receive(), SessionInput("text",text="No"))


class SessionProtocolParityTests(unittest.IsolatedAsyncioTestCase):
    async def test_browser_and_memory_transports_match_pre_extraction_user_first(self):
        await self.check_mode("user_first")

    async def test_browser_and_memory_transports_match_pre_extraction_bot_first_reset(self):
        await self.check_mode("bot_first")

    async def check_mode(self, mode):
        import main
        from session_scenarios import collect_protocol
        baseline=json.loads((Path(__file__).parent/'fixtures/session_protocol_baseline.json').read_text())
        for endpoint in (main.websocket_endpoint, None):
            with self.subTest(mode=mode,transport="browser" if endpoint else "memory"):
                self.assertEqual(await collect_protocol(mode,endpoint),baseline[mode])
