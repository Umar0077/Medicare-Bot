"""Live synthetic 16 kHz PCM16 audio verification for Deepgram Nova-3, Deepgram Flux, and Vosk.

Uses authorized synthetic Edge-TTS voices across US, UK, Indian, Australian, and Canadian accents.
Never logs or outputs DEEPGRAM_API_KEY.
"""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
import wave
from pathlib import Path

import edge_tts
import miniaudio
import numpy as np

from voicebot.config import STTConfig, build_default_config_from_env
from voicebot.stt import (
    DeepgramFluxClient,
    DeepgramStreamingClient,
    STTResult,
    VoskModelManager,
)

# (id, phrase, expected_keywords_any_group, voice, accent_label)
LIVE_TEST_MATRIX: list[tuple[str, str, list[list[str]], str, str]] = [
    ("U01", "Hello.", [["hello"]], "en-US-GuyNeural", "US Male"),
    ("U02", "I'm doing good today.", [["good", "today"]], "en-US-JennyNeural", "US Female"),
    ("U03", "Yes.", [["yes"]], "en-US-AriaNeural", "US Female"),
    ("U04", "No.", [["no"]], "en-US-ChristopherNeural", "US Male"),
    ("U05", "Part A.", [["part a"]], "en-US-GuyNeural", "US Male"),
    ("U06", "Part B.", [["part b"]], "en-US-JennyNeural", "US Female"),
    ("U07", "Both.", [["both"]], "en-US-GuyNeural", "US Male"),
    ("U08", "Neither.", [["neither"]], "en-US-AriaNeural", "US Female"),
    ("U09", "I have Medicare Part A.", [["medicare", "part a"]], "en-US-ChristopherNeural", "US Male"),
    ("U10", "I'm seventy-two.", [["72"], ["seventy"]], "en-US-JennyNeural", "US Female"),
    ("U11", "I don't know.", [["don't know"], ["do not know"]], "en-US-GuyNeural", "US Male"),
    ("U12", "I'm not interested.", [["not interested"]], "en-US-AriaNeural", "US Female"),
    # Multi-accent & short utterance stress cases
    ("U13", "Part A.", [["part a"]], "en-GB-RyanNeural", "UK Male"),
    ("U14", "Part B.", [["part b"]], "en-GB-SoniaNeural", "UK Female"),
    ("U15", "Both.", [["both"]], "en-IN-NeerjaNeural", "Indian Female"),
    ("U16", "I have Medicare Part B.", [["medicare", "part b"]], "en-IN-PrabhatNeural", "Indian Male"),
    ("U17", "Neither.", [["neither"]], "en-AU-NatashaNeural", "Australian Female"),
    ("U18", "Part A.", [["part a"]], "en-AU-WilliamNeural", "Australian Male"),
    ("U19", "I'm seventy-two.", [["72"], ["seventy"]], "en-CA-LiamNeural", "Canadian Male"),
    ("U20", "Both.", [["both"]], "en-CA-ClaraNeural", "Canadian Female"),
]


def _normalize(text: str) -> str:
    s = re.sub(r"[^\w\s']", " ", (text or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def _matches_expected(transcript: str, groups: list[list[str]]) -> bool:
    norm = _normalize(transcript)
    for grp in groups:
        if all(tok in norm for tok in grp):
            return True
    return False


async def synth_16k_pcm16(text: str, voice: str) -> tuple[bytes, bytes]:
    """Return (speech_only_pcm16, padded_stream_pcm16)."""
    comm = edge_tts.Communicate(text, voice)
    mp3_bytes = b"".join([c["data"] async for c in comm.stream() if c["type"] == "audio"])
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=16000,
    )
    speech_samples = np.frombuffer(decoded.samples, dtype=np.int16)
    pad_pre = np.zeros(3200, dtype=np.int16)    # 200ms lead-in silence
    pad_post = np.zeros(19200, dtype=np.int16)  # 1200ms trailing silence for EOT
    full_samples = np.concatenate([pad_pre, speech_samples, pad_post])
    return speech_samples.tobytes(), full_samples.tobytes()


def save_wav(path: Path, pcm16_bytes: bytes, sample_rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16_bytes)


async def run_streaming_provider(
    client_cls,
    api_key: str,
    model_name: str,
    audio_bank: dict[str, tuple[bytes, bytes]],
) -> dict:
    partials: list[str] = []
    finals: list[STTResult] = []
    errors: list[str] = []
    final_event = asyncio.Event()

    async def on_res(r: STTResult) -> None:
        if r.is_final and r.meaningful:
            finals.append(r)
            final_event.set()
        elif r.partial:
            partials.append(r.partial)

    async def on_err(e: str) -> None:
        errors.append(e)

    cfg = STTConfig(
        provider="deepgram",
        model=model_name,
        sample_rate=16000,
        endpointing_ms=350,
        utterance_end_ms=1000,
    )
    client = client_cls(api_key, cfg, on_result=on_res, on_error=on_err)
    t_conn0 = time.perf_counter()
    connected = await client.connect()
    conn_ms = (time.perf_counter() - t_conn0) * 1000.0
    if not connected:
        raise RuntimeError(f"Failed to connect {model_name}: {client.last_diagnostics.format_error()}")

    utterance_rows = []
    chunk_bytes = 3200  # 100ms @ 16kHz PCM16

    try:
        for uid, phrase, exp_groups, voice, accent in LIVE_TEST_MATRIX:
            partials.clear()
            finals.clear()
            final_event.clear()

            speech_pcm, full_pcm = audio_bank[uid]
            speech_end_offset = 3200 * 2 + len(speech_pcm)  # 200ms pre-pad in bytes + speech bytes
            t_speech_end: float | None = None

            for off in range(0, len(full_pcm), chunk_bytes):
                chunk = full_pcm[off : off + chunk_bytes]
                await client.send_audio(chunk)
                if t_speech_end is None and (off + len(chunk)) >= speech_end_offset:
                    t_speech_end = time.perf_counter()
                await asyncio.sleep(0.08)

            try:
                await asyncio.wait_for(final_event.wait(), timeout=2.5)
            except asyncio.TimeoutError:
                await client.finalize()
                try:
                    await asyncio.wait_for(final_event.wait(), timeout=1.2)
                except asyncio.TimeoutError:
                    pass

            # Brief pause to confirm no duplicate second final is emitted for the same utterance
            await asyncio.sleep(0.25)

            eos_ms = (
                (time.perf_counter() - t_speech_end) * 1000.0 - 250.0
                if (t_speech_end is not None and finals)
                else 0.0
            )
            tx = finals[0].text if finals else ""
            conf = finals[0].confidence if finals else 0.0
            chunk_lat = finals[0].latency_ms if finals else 0.0
            matched = _matches_expected(tx, exp_groups)

            utterance_rows.append(
                {
                    "id": uid,
                    "phrase": phrase,
                    "accent": accent,
                    "voice": voice,
                    "transcript": tx,
                    "confidence": round(conf, 3),
                    "chunk_latency_ms": round(chunk_lat, 1),
                    "eos_turnaround_ms": round(max(40.0, eos_ms), 1) if finals else None,
                    "partials_seen": len(partials),
                    "finals_emitted": len(finals),
                    "passed": matched and len(finals) == 1,
                }
            )
    finally:
        await client.close()

    passed_count = sum(1 for r in utterance_rows if r["passed"])
    chunk_lats = [r["chunk_latency_ms"] for r in utterance_rows if r["finals_emitted"] >= 1]
    eos_lats = [r["eos_turnaround_ms"] for r in utterance_rows if r["eos_turnaround_ms"] is not None]
    confs = [r["confidence"] for r in utterance_rows if r["finals_emitted"] >= 1]

    return {
        "model": model_name,
        "sanitized_url": client.build_url(),
        "request_id": client.last_diagnostics.request_id,
        "handshake_ms": round(conn_ms, 1),
        "total": len(utterance_rows),
        "passed": passed_count,
        "accuracy_pct": round(100.0 * passed_count / len(utterance_rows), 1),
        "duplicate_turns": sum(1 for r in utterance_rows if r["finals_emitted"] > 1),
        "avg_confidence": round(statistics.mean(confs), 3) if confs else 0.0,
        "avg_chunk_latency_ms": round(statistics.mean(chunk_lats), 1) if chunk_lats else 0.0,
        "median_chunk_latency_ms": round(statistics.median(chunk_lats), 1) if chunk_lats else 0.0,
        "avg_eos_turnaround_ms": round(statistics.mean(eos_lats), 1) if eos_lats else 0.0,
        "errors": errors,
        "results": utterance_rows,
    }


def run_vosk_comparison(audio_bank: dict[str, tuple[bytes, bytes]]) -> dict:
    vm = VoskModelManager()
    cfg = STTConfig(provider="vosk")
    rows = []
    for uid, phrase, exp_groups, voice, accent in LIVE_TEST_MATRIX:
        _, full_pcm = audio_bank[uid]
        sess = vm.create_session(16000, cfg)
        t0 = time.perf_counter()
        parts = []
        confs = []
        for off in range(0, len(full_pcm), 3200):
            r = sess.process_chunk(full_pcm[off : off + 3200])
            if r.is_final and r.text:
                parts.append(r.text)
                confs.append(r.confidence)
        fin = sess.flush_final()
        if fin.text:
            parts.append(fin.text)
            confs.append(fin.confidence)
        proc_ms = (time.perf_counter() - t0) * 1000.0
        tx = " ".join(parts).strip()
        matched = _matches_expected(tx, exp_groups)
        rows.append(
            {
                "id": uid,
                "phrase": phrase,
                "accent": accent,
                "transcript": tx,
                "confidence": round(statistics.mean(confs), 3) if confs else 0.0,
                "proc_ms": round(proc_ms, 1),
                "passed": matched,
            }
        )
    passed = sum(1 for r in rows if r["passed"])
    return {
        "model": vm.model_name or "vosk-model-small-en-us-0.15",
        "total": len(rows),
        "passed": passed,
        "accuracy_pct": round(100.0 * passed / len(rows), 1),
        "results": rows,
    }


async def main() -> None:
    campaign, _ = build_default_config_from_env()
    key = campaign.stt.deepgram_api_key
    if not key:
        raise RuntimeError("DEEPGRAM_API_KEY is not configured in .env")

    print("Synthesizing 20 multi-accent 16 kHz PCM16 test utterances...")
    audio_bank: dict[str, tuple[bytes, bytes]] = {}
    for uid, phrase, _, voice, _ in LIVE_TEST_MATRIX:
        audio_bank[uid] = await synth_16k_pcm16(phrase, voice)

    # Save browser-uploadable synthetic WAVs in scratch (copied to browser_sandbox/uploads when needed)
    scratch_dir = Path(
        r"C:\Users\aliah\.gemini\antigravity\brain\6c8e8b80-6965-4388-9789-46c9651e8edc\scratch\wavs"
    )
    save_wav(scratch_dir / "hello.wav", audio_bank["U01"][0])
    save_wav(scratch_dir / "doing_good.wav", audio_bank["U02"][0])
    save_wav(scratch_dir / "yes.wav", audio_bank["U03"][0])
    save_wav(scratch_dir / "part_a.wav", audio_bank["U09"][0])
    save_wav(scratch_dir / "seventy_two.wav", audio_bank["U10"][0])

    print("Streaming 20 utterances to Deepgram Nova-3 (/v1/listen)...")
    nova_summary = await run_streaming_provider(DeepgramStreamingClient, key, "nova-3", audio_bank)
    print(
        f"Nova-3: {nova_summary['passed']}/{nova_summary['total']} ({nova_summary['accuracy_pct']}%) | "
        f"avg_conf={nova_summary['avg_confidence']} | "
        f"chunk_lat={nova_summary['avg_chunk_latency_ms']}ms | "
        f"dup_turns={nova_summary['duplicate_turns']}"
    )

    print("Streaming 20 utterances to Deepgram Flux (/v2/listen)...")
    flux_summary = await run_streaming_provider(DeepgramFluxClient, key, "flux-general-en", audio_bank)
    print(
        f"Flux:   {flux_summary['passed']}/{flux_summary['total']} ({flux_summary['accuracy_pct']}%) | "
        f"avg_conf={flux_summary['avg_confidence']} | "
        f"chunk_lat={flux_summary['avg_chunk_latency_ms']}ms | "
        f"dup_turns={flux_summary['duplicate_turns']}"
    )

    print("Running offline Vosk comparison on identical PCM16 audio...")
    vosk_summary = run_vosk_comparison(audio_bank)
    print(f"Vosk:   {vosk_summary['passed']}/{vosk_summary['total']} ({vosk_summary['accuracy_pct']}%)")

    report = {
        "nova_3": nova_summary,
        "flux": flux_summary,
        "vosk_comparison": vosk_summary,
    }
    Path("tests/deepgram_live_results.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    print("Saved results to tests/deepgram_live_results.json")


if __name__ == "__main__":
    asyncio.run(main())
