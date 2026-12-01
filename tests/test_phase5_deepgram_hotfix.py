"""Phase 5 Hotfix regression tests for Deepgram HTTP 400 fix, BOM .env loading, Flux v2 separation, and strict diagnostics."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from websockets.datastructures import Headers
from websockets.exceptions import InvalidStatus
from websockets.http11 import Response as WsHttpResponse

from voicebot.config import STTConfig, load_dotenv_file
from voicebot.stt import (
    DeepgramFluxClient,
    DeepgramStreamingClient,
    STTResult,
    create_deepgram_client,
    extract_deepgram_diagnostics,
)


class TestPhase5DeepgramHotfix(unittest.IsolatedAsyncioTestCase):
    def test_utf8_bom_dotenv_loader_and_whitespace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            # Write UTF-8 BOM directly on line 1 where key is defined
            raw = b"\xef\xbb\xbfTEST_DG_BOM_KEY =  'sample_token_value_123'  \r\n"
            env_file.write_bytes(raw)
            os.environ.pop("TEST_DG_BOM_KEY", None)
            try:
                load_dotenv_file(str(env_file))
                self.assertEqual(os.environ.get("TEST_DG_BOM_KEY"), "sample_token_value_123")
            finally:
                os.environ.pop("TEST_DG_BOM_KEY", None)

    def test_http_400_handshake_diagnostics_extraction_sanitized(self) -> None:
        body = json.dumps(
            {
                "err_code": "Bad Request",
                "err_msg": "Bad Request: Received request with utterance_end_ms=900, but this is beneath the configured step size.",
                "request_id": "01a21e47-5e52-732c-a225-e8c98778a67b",
            }
        ).encode("utf-8")
        headers = Headers([("dg-request-id", "01a21e47-5e52-732c-a225-e8c98778a67b")])
        resp = WsHttpResponse(400, "Bad Request", headers, body)
        exc = InvalidStatus(resp)

        url = "wss://api.deepgram.com/v1/listen?model=nova-3&encoding=linear16&sample_rate=16000&channels=1"
        diag = extract_deepgram_diagnostics(exc, sanitized_url=url, model="nova-3")

        self.assertFalse(diag.connected)
        self.assertEqual(diag.http_status, 400)
        self.assertEqual(diag.request_id, "01a21e47-5e52-732c-a225-e8c98778a67b")
        self.assertEqual(diag.err_code, "Bad Request")
        self.assertIn("utterance_end_ms=900", diag.err_msg)
        self.assertIn("HTTP 400", diag.format_error())
        self.assertIn("01a21e47-5e52-732c-a225-e8c98778a67b", diag.format_error())

    async def test_flux_uses_v2_endpoint_and_pcm_keepalive_not_json_keepalive(self) -> None:
        async def _noop(_):
            pass

        cfg = STTConfig(provider="deepgram", model="flux-general-en", sample_rate=16000)
        client = create_deepgram_client("dummy_secret_not_logged", cfg, _noop, _noop)
        self.assertIsInstance(client, DeepgramFluxClient)

        flux_url = client.build_url()
        self.assertEqual(
            flux_url,
            "wss://api.deepgram.com/v2/listen?model=flux-general-en&encoding=linear16&sample_rate=16000",
        )
        self.assertNotIn("dummy_secret_not_logged", flux_url)

        # Verify finalize sends ForceEndTurn (not v1 Finalize)
        sent_frames: list[object] = []

        class _MockWS:
            async def send(self, payload: object) -> None:
                sent_frames.append(payload)

            async def close(self) -> None:
                pass

        client._ws = _MockWS()
        client.connected = True
        await client.finalize()
        self.assertEqual(sent_frames, [json.dumps({"type": "ForceEndTurn"})])

    async def test_nova3_handles_empty_transcript_speech_final_and_utterance_end(self) -> None:
        results: list[STTResult] = []

        async def _on_res(r: STTResult) -> None:
            results.append(r)

        async def _on_err(_: str) -> None:
            pass

        nova = DeepgramStreamingClient("dummy", STTConfig(model="nova-3"), _on_res, _on_err)

        class _FakeNovaWS:
            def __init__(self, frames: list[str]) -> None:
                self._frames = list(frames)

            def __aiter__(self):
                return self

            async def __anext__(self) -> str:
                if not self._frames:
                    raise StopAsyncIteration
                return self._frames.pop(0)

        # Simulate: interim -> is_final=True/speech_final=False -> trailing empty speech_final=True -> UtteranceEnd
        nova._ws = _FakeNovaWS(
            [
                json.dumps(
                    {
                        "type": "Results",
                        "is_final": False,
                        "speech_final": False,
                        "channel": {"alternatives": [{"transcript": "Part", "confidence": 0.9}]},
                    }
                ),
                json.dumps(
                    {
                        "type": "Results",
                        "is_final": True,
                        "speech_final": False,
                        "channel": {"alternatives": [{"transcript": "Part A.", "confidence": 0.99}]},
                    }
                ),
                json.dumps(
                    {
                        "type": "Results",
                        "is_final": True,
                        "speech_final": True,
                        "channel": {"alternatives": [{"transcript": "", "confidence": 0.0}]},
                    }
                ),
                json.dumps({"type": "UtteranceEnd", "channel": [0], "last_word_end": 1.1}),
            ]
        )
        nova.connected = True
        await nova._receive_loop()

        finals = [r for r in results if r.is_final]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, "Part A.")
        self.assertAlmostEqual(finals[0].confidence, 0.99, places=2)


if __name__ == "__main__":
    unittest.main()
