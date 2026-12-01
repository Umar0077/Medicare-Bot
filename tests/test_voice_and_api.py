"""Unit and integration tests for STT, TTS, voice profiles, APIs, and WebSockets."""

from __future__ import annotations

import asyncio
import os
import unittest

import numpy as np
from fastapi.testclient import TestClient

import main
from voicebot.config import STTConfig, TTSConfig, VoiceProfile
from voicebot.stt import (
    DeepgramFluxClient,
    DeepgramStreamingClient,
    STTResult,
    VoskSTTSession,
    create_deepgram_client,
    validate_pcm16_chunk,
)
from voicebot.tts import TTSManager, TTSProvider


class _MockFailingTTS(TTSProvider):
    async def synthesize(self, text, voice_id, rate="+0%", pitch="+0Hz", volume="+0%", timeout=10.0):
        raise TimeoutError("Simulated provider timeout")


class _MockSuccessTTS(TTSProvider):
    def __init__(self, tag: str = "SYNTH") -> None:
        self.calls: list[tuple[str, str]] = []
        self.tag = tag

    async def synthesize(self, text, voice_id, rate="+0%", pitch="+0Hz", volume="+0%", timeout=10.0):
        self.calls.append((text, voice_id))
        # Return dynamic bytes uniquely tied to input text (proves dynamic synthesis, not prerecorded)
        return f"{self.tag}:{voice_id}:{text}".encode("utf-8"), 12.5


class TestSTTAndTTS(unittest.IsolatedAsyncioTestCase):
    def test_pcm16_validation_and_noise_filtering(self) -> None:
        self.assertFalse(validate_pcm16_chunk(b"", 16000)[0])
        self.assertFalse(validate_pcm16_chunk(b"\x00\x01\x02", 16000)[0])
        self.assertFalse(validate_pcm16_chunk(b"\x00\x01", 4000)[0])
        self.assertTrue(validate_pcm16_chunk(b"\x00\x00" * 100, 16000)[0])

        sess = VoskSTTSession(model=None, sample_rate=16000, config=STTConfig())
        silence = np.zeros(1600, dtype=np.int16).tobytes()
        res = sess.process_chunk(silence)
        self.assertFalse(res.speech_detected)
        self.assertFalse(res.meaningful)
        self.assertFalse(sess._is_meaningful("uh", 0.9))
        self.assertFalse(sess._is_meaningful("yes", 0.2))
        self.assertTrue(sess._is_meaningful("yes", 0.9))

        # Duplicate suppression
        sess._recent_finals.append(("yes", asyncio.get_event_loop().time() if False else __import__("time").monotonic()))
        self.assertTrue(sess._is_duplicate("yes"))

        # Deepgram Nova-3 & separate Flux URL builder, utterance_end_ms>=1000 clamp, and factory
        async def _noop(_): pass
        dg_nova = DeepgramStreamingClient(
            "",
            STTConfig(provider="deepgram", model="nova-3", utterance_end_ms=900),
            _noop,
            _noop,
        )
        nova_url = dg_nova.build_url()
        self.assertIn("api.deepgram.com/v1/listen", nova_url)
        self.assertIn("model=nova-3", nova_url)
        self.assertIn("utterance_end_ms=1000", nova_url)
        self.assertNotIn("utterance_end_ms=900", nova_url)
        self.assertIn("keyterm=Medicare", nova_url)

        dg_flux = create_deepgram_client(
            "",
            STTConfig(provider="deepgram", model="flux-general-en"),
            _noop,
            _noop,
        )
        self.assertIsInstance(dg_flux, DeepgramFluxClient)
        flux_url = dg_flux.build_url()
        self.assertIn("api.deepgram.com/v2/listen", flux_url)
        self.assertIn("model=flux-general-en", flux_url)
        self.assertNotIn("utterance_end_ms", flux_url)
        self.assertNotIn("keyterm=", flux_url)

    async def test_deepgram_nova3_and_flux_event_accumulation(self) -> None:
        emitted: list[STTResult] = []
        errors: list[str] = []

        async def _on_res(r: STTResult) -> None:
            emitted.append(r)

        async def _on_err(e: str) -> None:
            errors.append(e)

        # 1. Missing API key returns structured error without throwing
        nova = DeepgramStreamingClient("", STTConfig(model="nova-3"), _on_res, _on_err)
        ok = await nova.connect()
        self.assertFalse(ok)
        self.assertEqual(nova.last_diagnostics.err_code, "MISSING_API_KEY")
        self.assertTrue(any("DEEPGRAM_API_KEY" in e for e in errors))

        # 2. Nova-3 multi-segment accumulation + UtteranceEnd emits exactly once
        nova._segment_buffer.extend(["I have", "Medicare Part A."])
        nova._segment_confs.extend([0.98, 0.99])
        await nova._flush_accumulated_segments()
        await nova._flush_accumulated_segments()  # Second call is no-op
        finals = [r for r in emitted if r.is_final]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "I have Medicare Part A.")
        self.assertTrue(finals[0].speech_final)

        # 3. Flux v2 TurnInfo separates partial Update from EndOfTurn & dedupes turn_index
        emitted.clear()
        flux = DeepgramFluxClient("", STTConfig(model="flux-general-en"), _on_res, _on_err)

        class _FakeFluxWS:
            def __init__(self, frames: list[str]) -> None:
                self._frames = list(frames)

            def __aiter__(self):
                return self

            async def __anext__(self) -> str:
                if not self._frames:
                    raise StopAsyncIteration
                return self._frames.pop(0)

        import json as _json
        flux._ws = _FakeFluxWS([
            _json.dumps({"type": "TurnInfo", "event": "Update", "turn_index": 0, "transcript": "Part", "end_of_turn_confidence": 0.1}),
            _json.dumps({"type": "TurnInfo", "event": "EndOfTurn", "turn_index": 0, "transcript": "Part A.", "end_of_turn_confidence": 0.88}),
            _json.dumps({"type": "TurnInfo", "event": "EndOfTurn", "turn_index": 0, "transcript": "Part A.", "end_of_turn_confidence": 0.88}),
        ])
        flux.connected = True
        await flux._receive_loop()
        partials = [r for r in emitted if not r.is_final]
        flux_finals = [r for r in emitted if r.is_final]
        self.assertEqual(len(partials), 1)
        self.assertEqual(partials[0].partial, "Part")
        self.assertEqual(len(flux_finals), 1)
        self.assertEqual(flux_finals[0].text, "Part A.")

    async def test_dynamic_tts_profiles_auth_and_fallback(self) -> None:
        profiles = {
            "default_synthetic": VoiceProfile(
                profile_id="default_synthetic",
                label="Default",
                provider="edge_tts",
                voice_id="en-US-EmmaNeural",
                authorized=True,
                is_custom=False,
            ),
            "voice_a": VoiceProfile(
                profile_id="voice_a",
                label="Voice A",
                provider="custom_http",
                voice_id="approved_id_a",
                authorized=False,  # Unauthorized!
                is_custom=True,
            ),
            "voice_b": VoiceProfile(
                profile_id="voice_b",
                label="Voice B",
                provider="custom_http",
                voice_id="",  # Missing voice ID!
                authorized=True,
                is_custom=True,
            ),
        }
        mock_edge = _MockSuccessTTS("EDGE")
        mock_custom = _MockFailingTTS()

        mgr = TTSManager(
            TTSConfig(custom_voice_authorized=False),
            profiles,
            edge_provider=mock_edge,
            custom_provider=mock_custom,
        )

        # Dynamic synthesis of brand new text
        r1 = await mgr.synthesize("Hello synthetic test sentence 12345.", profile_id="default_synthetic")
        self.assertEqual(r1.provider_used, "edge_tts")
        self.assertIn(b"Hello synthetic test sentence 12345.", r1.audio_bytes)

        # Unauthorized custom voice_a must be rejected and fall back to default_synthetic
        r2 = await mgr.synthesize("Testing voice A", profile_id="voice_a")
        self.assertTrue(r2.fallback_used)
        self.assertIn("not authorized", r2.error)
        self.assertEqual(r2.provider_used, "edge_tts")

        # Authorized custom voice_b with missing voice_id must fall back
        mgr_auth = TTSManager(
            TTSConfig(custom_voice_authorized=True),
            profiles,
            edge_provider=mock_edge,
            custom_provider=mock_custom,
        )
        r3 = await mgr_auth.synthesize("Testing voice B", profile_id="voice_b")
        self.assertTrue(r3.fallback_used)
        self.assertIn("no approved voice_id", r3.error)

        # Provider failure / timeout triggers fallback to edge_tts
        profiles["voice_a_ok"] = VoiceProfile(
            profile_id="voice_a_ok",
            label="Voice A OK",
            provider="custom_http",
            voice_id="approved_id_a",
            authorized=True,
            is_custom=True,
        )
        mgr_fail = TTSManager(
            TTSConfig(custom_voice_authorized=True, retry_limit=0),
            profiles,
            edge_provider=mock_edge,
            custom_provider=mock_custom,
        )
        r4 = await mgr_fail.synthesize("Fallback on timeout", profile_id="voice_a_ok")
        self.assertTrue(r4.fallback_used)
        self.assertEqual(r4.provider_used, "edge_tts")
        self.assertIn("timeout", r4.error.lower())


class TestFastAPIEndpointsAndWebSocket(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_health_ready_metrics_voices_and_campaign_auth(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/ready").status_code, 200)
        self.assertEqual(self.client.get("/metrics").status_code, 200)
        self.assertEqual(self.client.get("/test").status_code, 200)

        voices = self.client.get("/voices").json()
        ids = {p["profile_id"] for p in voices["profiles"]}
        self.assertEqual(
            ids,
            {"default_synthetic", "synthetic_ava", "synthetic_aria", "voice_a", "voice_b"},
        )

        # Campaign POST locked without CAMPAIGN_ADMIN_TOKEN
        old_tok = os.environ.pop("CAMPAIGN_ADMIN_TOKEN", None)
        try:
            r_locked = self.client.post("/campaign", json={"name": "c1"})
            self.assertEqual(r_locked.status_code, 403)

            os.environ["CAMPAIGN_ADMIN_TOKEN"] = "secret123"
            r_unauth = self.client.post(
                "/campaign", json={"name": "c1"}, headers={"X-Admin-Token": "wrong"}
            )
            self.assertEqual(r_unauth.status_code, 401)

            r_ok = self.client.post(
                "/campaign",
                json={"name": "default", "company_name": "Demo Partner"},
                headers={"X-Admin-Token": "secret123"},
            )
            self.assertEqual(r_ok.status_code, 200)
            # Restore original company name after test
            self.client.post(
                "/campaign",
                json={"name": "default", "company_name": "Low Insurance Cost Medicare"},
                headers={"X-Admin-Token": "secret123"},
            )
        finally:
            if old_tok is not None:
                os.environ["CAMPAIGN_ADMIN_TOKEN"] = old_tok
            else:
                os.environ.pop("CAMPAIGN_ADMIN_TOKEN", None)

    def test_websocket_end_to_end_and_disconnect(self) -> None:
        with self.client.websocket_connect("/ws/test_ws_1") as ws:
            # User-first mode: initial state is WAITING_FOR_USER and bot stays silent
            first_state = ws.receive_text()
            self.assertIn("WAITING_FOR_USER", first_state)
            ctrl_listen = ws.receive_text()
            self.assertIn("listening", ctrl_listen)

            # User speaks first
            ws.send_text("Hello")
            got_lisa_greeting = False
            for _ in range(80):
                msg = ws.receive()
                if msg.get("text") and '"speaker": "bot"' in msg["text"] and "Lisa" in msg["text"] and "Low Insurance Cost Medicare" in msg["text"]:
                    got_lisa_greeting = True
                    break
            self.assertTrue(got_lisa_greeting)

            ws.send_text("I'm doing good, go ahead")
            got_medicare_q = False
            for _ in range(80):
                msg = ws.receive()
                if msg.get("text") and "Medicare Part A or Part B" in msg["text"]:
                    got_medicare_q = True
                    break
            self.assertTrue(got_medicare_q)

    def test_strict_deepgram_mode_prevents_silent_vosk_fallback(self) -> None:
        import json as _json

        # Temporarily clear deepgram_api_key on active campaign to simulate failed Deepgram
        orig_cfg = main.campaign_store.get()
        no_key_stt = STTConfig(
            provider="deepgram",
            model="nova-3",
            deepgram_api_key="",
            strict_deepgram=False,
        )
        temp_cfg = main.CampaignConfig(
            name=orig_cfg.name,
            company_name=orig_cfg.company_name,
            bot_name=orig_cfg.bot_name,
            stt=no_key_stt,
            tts=orig_cfg.tts,
            llm=orig_cfg.llm,
            screening=orig_cfg.screening,
        )
        main.campaign_store.upsert(temp_cfg, set_active=True)
        try:
            with self.client.websocket_connect("/ws/test_strict_dg") as ws:
                # Normal mode falls back to Vosk with explicit Offline Fallback status
                s1 = _json.loads(ws.receive_text())
                self.assertEqual(s1["requested_stt_provider"], "deepgram")
                self.assertEqual(s1["stt_provider"], "vosk")
                self.assertIn("Offline Fallback", s1["stt_conn_status"])
                ws.receive_text()  # listening ctrl

                # Enable Strict Deepgram Mode -> must report Connection Failed & stt_provider == "none"
                ws.send_text(_json.dumps({"type": "control", "strictDeepgram": True}))
                got_strict_fail = False
                for _ in range(6):
                    frame = _json.loads(ws.receive_text())
                    if frame.get("type") == "state" and frame.get("stt_conn_status") == "Connection Failed":
                        self.assertEqual(frame["stt_provider"], "none")
                        self.assertEqual(frame["requested_stt_provider"], "deepgram")
                        self.assertTrue(bool(frame.get("stt_fallback_reason")))
                        got_strict_fail = True
                        break
                self.assertTrue(got_strict_fail)
        finally:
            main.campaign_store.upsert(orig_cfg, set_active=True)
