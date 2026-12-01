"""Stress, concurrency, repeated reset, and real-time barge-in regression tests."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
import tracemalloc
import unittest

import numpy as np
from fastapi.testclient import TestClient

import main
from voicebot.config import CampaignConfig, ScreeningCriteriaConfig
from voicebot.models import ConversationState, SessionContext
from voicebot.state_machine import ConversationEngine
from voicebot.stt import VoskModelManager
from voicebot.tts import sanitize_for_tts


def _recv_until(ws, predicate, max_frames: int = 30) -> bool:
    for _ in range(max_frames):
        msg = ws.receive()
        txt = msg.get("text")
        if txt and predicate(txt):
            return True
    return False


class TestStressAndBargeIn(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_user_first_silence_and_diagnostics_mode(self) -> None:
        with self.client.websocket_connect("/ws/user_first_diag") as ws:
            state_msg = ws.receive_text()
            self.assertIn("WAITING_FOR_USER", state_msg)
            listen_msg = ws.receive_text()
            self.assertIn("listening", listen_msg)

            # Send silent PCM16 chunks -> must NOT trigger bot speech
            silent_pcm = np.zeros(4000, dtype=np.int16).tobytes()
            for _ in range(5):
                ws.send_bytes(silent_pcm)

            # Enable diagnostics mode -> text utterance must NOT advance conversation
            ws.send_text(json.dumps({"type": "control", "diagnosticsMode": True}))
            self.assertTrue(_recv_until(ws, lambda t: '"diagnostics_mode": true' in t))
            ws.send_text("Hello diagnostic test")
            self.assertTrue(_recv_until(ws, lambda t: '"speaker": "user"' in t))
            self.assertTrue(_recv_until(ws, lambda t: '"state": "WAITING_FOR_USER"' in t))

    def test_tts_sanitization_never_speaks_internal_tokens(self) -> None:
        raw = "**Hello** WAITING_FOR_USER {company_name} `code` [TRANSFER] [DROP] Hello."
        cleaned = sanitize_for_tts(raw)
        self.assertNotIn("WAITING_FOR_USER", cleaned)
        self.assertNotIn("[TRANSFER]", cleaned)
        self.assertNotIn("[DROP]", cleaned)
        self.assertNotIn("{company_name}", cleaned)
        self.assertNotIn("**", cleaned)
        dup = sanitize_for_tts("How are you? How are you?")
        self.assertEqual(dup, "How are you?")

    def test_repeated_resets_and_interruptions_over_websocket(self) -> None:
        with self.client.websocket_connect("/ws/stress_barge_1") as ws:
            # User-first: starts in WAITING_FOR_USER
            self.assertTrue(_recv_until(ws, lambda t: '"state": "WAITING_FOR_USER"' in t))

            # User says Hello -> Lisa introduces herself
            ws.send_text("Hello")
            self.assertTrue(
                _recv_until(ws, lambda t: '"speaker": "bot"' in t and "lisa" in t.lower())
            )

            # Rapid interruption 1: send text while bot may still be speaking
            ws.send_text("Who are you?")
            self.assertTrue(
                _recv_until(ws, lambda t: '"speaker": "bot"' in t and "automated assistant" in t.lower())
            )

            # Reset session -> back to silent WAITING_FOR_USER
            ws.send_text(json.dumps({"type": "control", "action": "reset"}))
            self.assertTrue(
                _recv_until(ws, lambda t: '"state": "WAITING_FOR_USER"' in t)
            )

            # Complete full 3-stage flow after reset
            for utt in [
                "Hello",
                "I am good, go ahead",
                "I have both Part A and Part B",
                "I am 70",
                "Yes, please connect me",
            ]:
                ws.send_text(utt)
                self.assertTrue(_recv_until(ws, lambda t: '"speaker": "bot"' in t))

            self.assertTrue(
                _recv_until(ws, lambda t: "TRANSFER_READY" in t or "[TRANSFER]" in t)
            )

    def test_consecutive_conversations_memory_stability(self) -> None:
        tracemalloc.start()
        engine = ConversationEngine(llm_provider=None)
        cfg = CampaignConfig(
            company_name="Acme Demo",
            screening=ScreeningCriteriaConfig(enabled=True, compliance_approved=True),
        )

        async def run_25_sessions() -> list[float]:
            latencies = []
            for i in range(25):
                ctx = SessionContext(client_id=f"mem_{i}")
                engine.start_session(ctx, cfg)
                for utt in [
                    "I'm good, go ahead",
                    "Both Part A and Part B",
                    "I'm 69",
                    "Yes, connect me",
                ]:
                    t0 = time.perf_counter()
                    await engine.handle_turn(ctx, utt)
                    latencies.append((time.perf_counter() - t0) * 1000.0)
                assert ctx.state == ConversationState.TRANSFER_READY
            return latencies

        lats = asyncio.run(run_25_sessions())
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        self.assertLess(peak / (1024 * 1024), 20.0)
        self.assertLess(statistics.mean(lats), 5.0)

    def test_stt_pipeline_latency_distribution(self) -> None:
        vm = VoskModelManager()
        cfg = CampaignConfig()
        sess = vm.create_session(16000, cfg.stt)
        pcm = np.zeros(4000, dtype=np.int16).tobytes()
        sess.process_chunk(pcm)  # Warm up decoder lattice
        lats = []
        for _ in range(40):
            r = sess.process_chunk(pcm)
            lats.append(r.latency_ms)
        lats_sorted = sorted(lats)
        med = statistics.median(lats)
        avg = statistics.mean(lats)
        self.assertLess(med, 50.0)
        self.assertLess(avg, 100.0)
