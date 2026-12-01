"""Phase 7 live audio-based benchmark comparing endpointing (350/500/650/750/900 ms)
and old immediate-flush vs new adaptive turn completion on identical synthetic PCM16 audio."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
import wave
from pathlib import Path

import edge_tts
import miniaudio
import numpy as np

from voicebot.config import STTConfig, build_default_config_from_env
from voicebot.models import ConversationState
from voicebot.nlu import detect_voluntary_disability_medicare, interpret_medicare_coverage, mentions_medicare_card, parse_age
from voicebot.stt import DeepgramStreamingClient, STTResult
from voicebot.turn_completion import assess_utterance_completeness, merge_transcript_segments


UPLOAD_DIR = Path(
    r"C:\Users\aliah\.gemini\antigravity\brain\6c8e8b80-6965-4388-9789-46c9651e8edc\browser_sandbox\uploads"
)


async def synth_segment_pcm16(text: str, voice: str = "en-US-GuyNeural") -> np.ndarray:
    comm = edge_tts.Communicate(text, voice)
    mp3_bytes = b"".join([c["data"] async for c in comm.stream() if c["type"] == "audio"])
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=16000,
    )
    arr = np.frombuffer(decoded.samples, dtype=np.int16)
    # Trim leading/trailing near-silence (<120 amplitude) so calibrated pauses are exact!
    nz = np.where(np.abs(arr) > 120)[0]
    if nz.size > 0:
        lo = max(0, int(nz[0]) - 320)
        hi = min(arr.size, int(nz[-1]) + 320)
        return arr[lo:hi]
    return arr


async def build_audio_with_pauses(
    parts: list[tuple[str, int]],
    voice: str = "en-US-GuyNeural",
) -> tuple[bytes, float]:
    """Build 16 kHz PCM16 audio with calibrated silence gaps (ms) between segments.
    Returns (pcm16_bytes, speech_end_offset_sec_from_start).
    """
    chunks: list[np.ndarray] = [np.zeros(int(16000 * 0.20), dtype=np.int16)]
    for text, pause_after_ms in parts:
        seg = await synth_segment_pcm16(text, voice=voice)
        chunks.append(seg)
        if pause_after_ms > 0:
            chunks.append(np.zeros(int(16000 * (pause_after_ms / 1000.0)), dtype=np.int16))
    speech_end_samples = sum(c.size for c in chunks)
    # Append 1600ms trailing silence for clean Deepgram EOS
    chunks.append(np.zeros(int(16000 * 1.60), dtype=np.int16))
    full = np.concatenate(chunks)
    return full.tobytes(), speech_end_samples / 16000.0


def save_wav(path: Path, pcm16_bytes: bytes, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16_bytes)


async def run_case_on_deepgram(
    api_key: str,
    pcm16_bytes: bytes,
    speech_end_sec: float,
    endpointing_ms: int,
    adaptive: bool,
    conv_state: ConversationState,
) -> dict:
    emitted_turns: list[tuple[str, float]] = []
    premature_triggers = 0
    done_event = asyncio.Event()

    pending_text = ""
    cont_task: asyncio.Task | None = None
    last_interim = ""
    speech_active = False

    async def flush_now(t_mark: float) -> None:
        nonlocal pending_text, cont_task
        if pending_text:
            emitted_turns.append((pending_text, t_mark))
            pending_text = ""
        cont_task = None

    t_stream_start = 0.0

    async def on_res(r: STTResult) -> None:
        nonlocal pending_text, cont_task, last_interim, speech_active, premature_triggers
        now = time.perf_counter()
        if not r.is_final:
            speech_active = bool(r.speech_detected or r.partial)
            if r.partial:
                last_interim = r.partial
            if adaptive and cont_task and not cont_task.done():
                cont_task.cancel()
            return

        speech_active = False
        last_interim = ""
        if not r.meaningful or not r.text.strip():
            return

        if not adaptive:
            # Legacy baseline: flush immediately on every Deepgram speech_final!
            emitted_turns.append((r.text.strip(), now))
            if (now - t_stream_start) < speech_end_sec:
                premature_triggers += 1
            return

        # New Phase 7 adaptive turn completion
        pending_text = merge_transcript_segments(pending_text, r.text.strip())
        assess = assess_utterance_completeness(
            pending_text,
            conv_state,
            has_active_interim=False,
            speech_active=speech_active,
        )
        if assess.continuation_window_ms <= 0 or assess.is_immediate_stop:
            if cont_task and not cont_task.done():
                cont_task.cancel()
            await flush_now(now)
            if (now - t_stream_start) < speech_end_sec:
                premature_triggers += 1
            return

        if cont_task and not cont_task.done():
            cont_task.cancel()

        async def _wait_flush(delay_s: float) -> None:
            try:
                await asyncio.sleep(delay_s)
                t_done = time.perf_counter()
                await flush_now(t_done)
                done_event.set()
            except asyncio.CancelledError:
                pass

        cont_task = asyncio.create_task(_wait_flush(assess.continuation_window_ms / 1000.0))

    async def on_err(err: str) -> None:
        print("DG error:", err)

    cfg = STTConfig(
        provider="deepgram",
        model="nova-3",
        sample_rate=16000,
        endpointing_ms=endpointing_ms,
        utterance_end_ms=1200,
    )
    client = DeepgramStreamingClient(api_key, cfg, on_result=on_res, on_error=on_err)
    ok = await client.connect()
    assert ok, f"Deepgram failed to connect: {client.last_diagnostics.format_error()}"

    t_stream_start = time.perf_counter()
    chunk_bytes = 3200  # 100ms @ 16kHz PCM16
    for off in range(0, len(pcm16_bytes), chunk_bytes):
        await client.send_audio(pcm16_bytes[off : off + chunk_bytes])
        await asyncio.sleep(0.10)

    # Wait up to 2.8s for any pending adaptive continuation timer
    deadline = time.perf_counter() + 2.8
    while time.perf_counter() < deadline:
        if emitted_turns and (cont_task is None or cont_task.done()):
            # Give 350ms to be sure no trailing segments are still arriving
            await asyncio.sleep(0.35)
            break
        await asyncio.sleep(0.10)

    if cont_task and not cont_task.done():
        await cont_task
    await client.close()

    first_turn_lat_ms = None
    last_turn_lat_ms = None
    if emitted_turns:
        first_turn_lat_ms = round((emitted_turns[0][1] - (t_stream_start + speech_end_sec)) * 1000.0, 1)
        last_turn_lat_ms = round((emitted_turns[-1][1] - (t_stream_start + speech_end_sec)) * 1000.0, 1)

    return {
        "turns": [t for t, _ in emitted_turns],
        "turn_count": len(emitted_turns),
        "premature_triggers": premature_triggers,
        "final_combined": emitted_turns[-1][0] if emitted_turns else "",
        "eos_latency_ms": last_turn_lat_ms,
        "first_trigger_rel_ms": first_turn_lat_ms,
    }


async def main_bench() -> None:
    cfg, _ = build_default_config_from_env()
    api_key = cfg.stt.deepgram_api_key
    assert api_key, "DEEPGRAM_API_KEY required for live Phase 7 audio benchmark."

    # Build identical synthetic PCM16 test bank once
    audio_specs = [
        (
            "short_hello",
            "short",
            ConversationState.WAITING_FOR_USER,
            [("Hello.", 0)],
            lambda t: "hello" in t.lower(),
        ),
        (
            "short_part_a",
            "short",
            ConversationState.MEDICARE_QUESTION,
            [("Part A.", 0)],
            lambda t: interpret_medicare_coverage(t, True).confirmed_coverage is not None,
        ),
        (
            "pause_300ms_parts",
            "long_pause_300",
            ConversationState.MEDICARE_QUESTION,
            [("I have Part A", 300), ("and Part B.", 0)],
            lambda t: interpret_medicare_coverage(t, True).confirmed_coverage is not None
            and interpret_medicare_coverage(t, True).confirmed_coverage.value == "BOTH",
        ),
        (
            "frag_500ms_reported",
            "long_pause_500",
            ConversationState.AGE_QUESTION,
            [("I am", 500), ("58 years old,", 500), ("but I have a disability.", 0)],
            lambda t: parse_age(t).age == 58 and detect_voluntary_disability_medicare(t) is True,
        ),
        (
            "frag_750ms_reported",
            "long_pause_750",
            ConversationState.AGE_QUESTION,
            [("I am", 750), ("58 years old, but I have a disability.", 0)],
            lambda t: parse_age(t).age == 58 and detect_voluntary_disability_medicare(t) is True,
        ),
        (
            "frag_1000ms_reported",
            "long_pause_1000",
            ConversationState.AGE_QUESTION,
            [("I am", 1000), ("58 years old, but I have a disability.", 0)],
            lambda t: parse_age(t).age == 58 and detect_voluntary_disability_medicare(t) is True,
        ),
        (
            "frag_1500ms_reported",
            "long_pause_1500",
            ConversationState.AGE_QUESTION,
            [("I am", 1500), ("58 years old, but I have a disability.", 0)],
            lambda t: parse_age(t).age == 58 and detect_voluntary_disability_medicare(t) is True,
        ),
        (
            "card_possession_only",
            "card",
            ConversationState.MEDICARE_QUESTION,
            [("I have the red, white and blue Medicare card.", 0)],
            lambda t: mentions_medicare_card(t) is True
            and interpret_medicare_coverage(t, True).confirmed_coverage is None,
        ),
        (
            "card_both_confirmed",
            "card",
            ConversationState.MEDICARE_QUESTION,
            [("My card says", 500), ("Hospital Part A and Medical Part B.", 0)],
            lambda t: interpret_medicare_coverage(t, True).confirmed_coverage is not None
            and interpret_medicare_coverage(t, True).confirmed_coverage.value == "BOTH",
        ),
    ]

    bank: dict[str, tuple[bytes, float]] = {}
    for name, _, _, parts, _ in audio_specs:
        pcm, end_sec = await build_audio_with_pauses(parts)
        bank[name] = (pcm, end_sec)

    # Stage key WAV files for Phase 7 live browser verification
    save_wav(UPLOAD_DIR / "frag_58_disability.wav", bank["frag_750ms_reported"][0])
    save_wav(UPLOAD_DIR / "frag_58_long_pause.wav", bank["frag_1000ms_reported"][0])
    save_wav(UPLOAD_DIR / "card_only.wav", bank["card_possession_only"][0])
    save_wav(UPLOAD_DIR / "card_both.wav", bank["card_both_confirmed"][0])

    # Benchmark configurations: legacy 350ms vs new adaptive 500/650/750/900ms
    configs = [
        ("baseline_350ms_legacy", 350, False),
        ("adaptive_500ms", 500, True),
        ("adaptive_650ms", 650, True),
        ("adaptive_750ms", 750, True),
        ("adaptive_900ms", 900, True),
    ]

    report: dict[str, dict] = {}
    for label, ep_ms, adaptive in configs:
        rows = []
        short_lats = []
        long_lats = []
        premature_count = 0
        lost_or_split = 0
        dup_bot_responses = 0
        passed = 0

        for name, kind, st, _parts, check_fn in audio_specs:
            pcm, end_sec = bank[name]
            res = await run_case_on_deepgram(api_key, pcm, end_sec, ep_ms, adaptive, st)
            single_complete_turn = res["turn_count"] == 1
            semantic_ok = bool(res["turns"]) and single_complete_turn and check_fn(res["final_combined"])
            if semantic_ok:
                passed += 1
            if res["premature_triggers"] > 0 or res["turn_count"] > 1:
                premature_count += 1
                dup_bot_responses += max(0, res["turn_count"] - 1)
            if not single_complete_turn or not semantic_ok:
                lost_or_split += 1
            if res["eos_latency_ms"] is not None:
                if kind == "short":
                    short_lats.append(res["eos_latency_ms"])
                elif kind.startswith("long"):
                    long_lats.append(res["eos_latency_ms"])
            rows.append(
                {
                    "case": name,
                    "kind": kind,
                    "turns": res["turns"],
                    "turn_count": res["turn_count"],
                    "premature_triggers": res["premature_triggers"],
                    "eos_latency_ms": res["eos_latency_ms"],
                    "passed": semantic_ok,
                }
            )
            print(f"[{label}] {name}: ok={semantic_ok} turns={res['turns']} eos={res['eos_latency_ms']}ms")

        total = len(audio_specs)
        report[label] = {
            "endpointing_ms": ep_ms,
            "adaptive": adaptive,
            "total_cases": total,
            "passed_cases": passed,
            "completion_accuracy_pct": round(100.0 * passed / total, 1),
            "premature_turn_cases": premature_count,
            "lost_or_split_cases": lost_or_split,
            "duplicate_bot_responses": dup_bot_responses,
            "short_answer_median_eos_ms": round(statistics.median(short_lats), 1) if short_lats else None,
            "long_answer_median_eos_ms": round(statistics.median(long_lats), 1) if long_lats else None,
            "details": rows,
        }

    out_path = Path("tests/phase7_audio_benchmark.json")
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved Phase 7 benchmark to {out_path}")


if __name__ == "__main__":
    asyncio.run(main_bench())
