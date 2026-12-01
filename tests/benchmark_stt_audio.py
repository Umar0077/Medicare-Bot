"""100-utterance real audio STT benchmark using Edge TTS + miniaudio 16kHz PCM16."""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import time
from pathlib import Path

import edge_tts
import miniaudio
import numpy as np

from voicebot.config import STTConfig, load_dotenv_file
from voicebot.stt import VoskModelManager


# 100 diverse authorized synthetic utterances (phrase, critical_tokens, voice, rate, add_noise)
UTTERANCES: list[tuple[str, list[str], str, str, bool]] = [
    # Greetings & confirmations (1-20)
    ("Hello.", ["hello"], "en-US-GuyNeural", "+0%", False),
    ("Hi there.", ["hi"], "en-US-JennyNeural", "+0%", False),
    ("I'm doing good.", ["good"], "en-US-GuyNeural", "+0%", False),
    ("I'm fine, thank you.", ["fine"], "en-US-AriaNeural", "+10%", False),
    ("Doing great.", ["great"], "en-US-ChristopherNeural", "+0%", False),
    ("Pretty good.", ["good"], "en-US-GuyNeural", "-10%", False),
    ("I'm okay.", ["okay"], "en-US-JennyNeural", "+0%", False),
    ("Yes.", ["yes"], "en-US-GuyNeural", "+0%", False),
    ("Yeah.", ["yeah"], "en-US-ChristopherNeural", "+0%", False),
    ("No.", ["no"], "en-US-GuyNeural", "+0%", False),
    ("Yes, go ahead.", ["yes", "go"], "en-US-AriaNeural", "+0%", False),
    ("Yes, continue please.", ["yes", "continue"], "en-US-GuyNeural", "+0%", False),
    ("Sure, that's fine.", ["sure"], "en-US-JennyNeural", "+15%", False),
    ("I'm doing well today.", ["well"], "en-US-GuyNeural", "+0%", True),
    ("Good morning.", ["good"], "en-US-AriaNeural", "+0%", False),
    ("Who are you?", ["who"], "en-US-GuyNeural", "+0%", False),
    ("Where are you calling from?", ["calling"], "en-US-JennyNeural", "+0%", False),
    ("Can you repeat that?", ["repeat"], "en-US-ChristopherNeural", "+0%", False),
    ("Excuse me?", ["excuse"], "en-US-GuyNeural", "+0%", False),
    ("Hold on a second.", ["hold"], "en-US-AriaNeural", "+0%", False),
    # Medicare Part A / B / Both / Neither / Card (21-55)
    ("Part A.", ["part"], "en-US-GuyNeural", "+0%", False),
    ("Part B.", ["part"], "en-US-GuyNeural", "+0%", False),
    ("Both.", ["both"], "en-US-GuyNeural", "+0%", False),
    ("Neither.", ["neither"], "en-US-GuyNeural", "+0%", False),
    ("I have Part A.", ["part"], "en-US-GuyNeural", "+0%", False),
    ("I have Part B.", ["part"], "en-US-JennyNeural", "+0%", False),
    ("I have both Part A and Part B.", ["both", "part"], "en-US-ChristopherNeural", "+0%", False),
    ("I only have Part A.", ["only", "part"], "en-US-AriaNeural", "+0%", False),
    ("I only have Part B.", ["only", "part"], "en-US-GuyNeural", "+10%", False),
    ("I have hospital coverage.", ["hospital"], "en-US-JennyNeural", "+0%", False),
    ("I have medical coverage.", ["medical"], "en-US-ChristopherNeural", "+0%", False),
    ("I don't have either.", ["either"], "en-US-GuyNeural", "+0%", False),
    ("I don't know.", ["know"], "en-US-AriaNeural", "+0%", False),
    ("I'm not sure.", ["sure"], "en-US-GuyNeural", "+0%", False),
    ("I think I have Part A.", ["think", "part"], "en-US-JennyNeural", "+0%", False),
    ("I have the red, white and blue card.", ["card"], "en-US-ChristopherNeural", "+0%", False),
    ("Part A.", ["part"], "en-US-AvaNeural", "+15%", False),
    ("Part B.", ["part"], "en-US-AvaNeural", "-10%", False),
    ("Both.", ["both"], "en-US-ChristopherNeural", "+10%", True),
    ("I have both.", ["both"], "en-US-GuyNeural", "+0%", True),
    ("I don't have Medicare.", ["medicare"], "en-US-JennyNeural", "+0%", False),
    ("What is Part B?", ["what", "part"], "en-US-GuyNeural", "+0%", False),
    ("I have Part A and Part B.", ["part"], "en-US-AriaNeural", "+0%", False),
    ("Hospital and medical.", ["hospital", "medical"], "en-US-GuyNeural", "+0%", False),
    ("Original Medicare.", ["medicare"], "en-US-JennyNeural", "+0%", False),
    ("I'm unsure about that.", ["unsure"], "en-US-ChristopherNeural", "+0%", False),
    ("No Medicare.", ["no", "medicare"], "en-US-GuyNeural", "+0%", False),
    ("Yes, I have it.", ["yes"], "en-US-AriaNeural", "+0%", False),
    ("Both of them.", ["both"], "en-US-GuyNeural", "+0%", False),
    ("Part A only.", ["part", "only"], "en-US-JennyNeural", "+0%", False),
    ("Part B only.", ["part", "only"], "en-US-ChristopherNeural", "+0%", False),
    ("I have A and B.", ["have"], "en-US-GuyNeural", "+0%", False),
    ("No, I don't have that.", ["no"], "en-US-AriaNeural", "+0%", False),
    ("I think so.", ["think"], "en-US-GuyNeural", "+0%", True),
    ("Maybe both.", ["maybe", "both"], "en-US-JennyNeural", "+0%", False),
    # Spoken & numerical ages (56-80)
    ("Sixty-five.", ["sixty"], "en-US-GuyNeural", "+0%", False),
    ("Seventy-two.", ["seventy"], "en-US-JennyNeural", "+0%", False),
    ("Eighty-five.", ["eighty"], "en-US-ChristopherNeural", "+0%", False),
    ("I'm sixty-nine.", ["sixty"], "en-US-AriaNeural", "+0%", False),
    ("I just turned seventy.", ["seventy"], "en-US-GuyNeural", "+0%", False),
    ("I am sixty-four.", ["sixty"], "en-US-JennyNeural", "+0%", False),
    ("I am eighty-six.", ["eighty"], "en-US-ChristopherNeural", "+0%", False),
    ("I'll be sixty-five next month.", ["sixty"], "en-US-GuyNeural", "+0%", False),
    ("I'm in my seventies.", ["seventies"], "en-US-AriaNeural", "+0%", False),
    ("Seventy.", ["seventy"], "en-US-GuyNeural", "+15%", False),
    ("Sixty-eight.", ["sixty"], "en-US-JennyNeural", "-10%", False),
    ("Seventy-four.", ["seventy"], "en-US-ChristopherNeural", "+0%", True),
    ("Eighty-one.", ["eighty"], "en-US-GuyNeural", "+0%", False),
    ("Fifty-eight.", ["fifty"], "en-US-AriaNeural", "+0%", False),
    ("I'm seventy-five years old.", ["seventy"], "en-US-GuyNeural", "+0%", False),
    ("Sixty-six.", ["sixty"], "en-US-JennyNeural", "+0%", False),
    ("Seventy-nine.", ["seventy"], "en-US-ChristopherNeural", "+0%", False),
    ("Eighty.", ["eighty"], "en-US-GuyNeural", "+0%", False),
    ("Sixty-three.", ["sixty"], "en-US-AriaNeural", "+0%", False),
    ("Ninety.", ["ninety"], "en-US-GuyNeural", "+0%", False),
    ("I'm sixty-seven.", ["sixty"], "en-US-JennyNeural", "+0%", True),
    ("I'm seventy-one.", ["seventy"], "en-US-ChristopherNeural", "+0%", False),
    ("I'm eighty-two.", ["eighty"], "en-US-GuyNeural", "+0%", False),
    ("I prefer not to say.", ["not"], "en-US-AriaNeural", "+0%", False),
    ("I'd rather not say my age.", ["not"], "en-US-GuyNeural", "+0%", False),
    # Stop, refusal, DNC, negative controls & unrelated (81-100)
    ("Not interested.", ["not", "interested"], "en-US-GuyNeural", "+0%", False),
    ("No thank you.", ["no", "thank"], "en-US-JennyNeural", "+0%", False),
    ("Stop calling.", ["stop"], "en-US-ChristopherNeural", "+0%", False),
    ("Put me on your do not call list.", ["do", "not", "call"], "en-US-AriaNeural", "+0%", False),
    ("Take me off your list.", ["off", "list"], "en-US-GuyNeural", "+0%", False),
    ("Goodbye.", ["goodbye"], "en-US-JennyNeural", "+0%", False),
    ("I want to speak to a human.", ["human"], "en-US-ChristopherNeural", "+0%", False),
    ("Yes, please connect me.", ["yes", "connect"], "en-US-GuyNeural", "+0%", False),
    ("No, do not connect me.", ["no", "connect"], "en-US-AriaNeural", "+0%", False),
    ("Actually, I meant Part B.", ["meant", "part"], "en-US-GuyNeural", "+0%", False),
    ("I have disability Medicare.", ["disability", "medicare"], "en-US-JennyNeural", "+0%", False),
    ("What is the weather today?", ["weather"], "en-US-ChristopherNeural", "+0%", False),
    ("I like gardening on weekends.", ["gardening"], "en-US-GuyNeural", "+0%", False),
    ("Please speak slower.", ["slower"], "en-US-AriaNeural", "+0%", False),
    ("Why are you asking that?", ["why", "asking"], "en-US-GuyNeural", "+0%", False),
    ("Are you a robot?", ["robot"], "en-US-JennyNeural", "+0%", False),
    ("Wait a second.", ["wait"], "en-US-ChristopherNeural", "+0%", False),
    ("I have to go now.", ["go"], "en-US-GuyNeural", "+0%", False),
    ("My zip code is nine zero two one zero.", ["zip"], "en-US-AriaNeural", "+0%", False),
    ("Thank you very much.", ["thank"], "en-US-GuyNeural", "+0%", False),
]


async def synth_pcm16(text: str, voice: str, rate: str, add_noise: bool) -> bytes:
    comm = edge_tts.Communicate(text, voice, rate=rate)
    mp3_chunks = [c["data"] async for c in comm.stream() if c["type"] == "audio"]
    mp3_bytes = b"".join(mp3_chunks)
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=16000,
    )
    samples = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32)
    if add_noise:
        samples = samples + np.random.normal(0, 120, samples.shape)
    samples = np.clip(samples, -32768, 32767).astype(np.int16)
    # Pad 300ms silence before & 400ms after to match real VAD onset/end
    pad_pre = np.zeros(4800, dtype=np.int16)
    pad_post = np.zeros(6400, dtype=np.int16)
    return np.concatenate([pad_pre, samples, pad_post]).tobytes()


async def main() -> None:
    load_dotenv_file()
    vm = VoskModelManager()
    cfg = STTConfig()
    results = []
    latencies = []
    crit_hits = 0

    for idx, (phrase, crit_tokens, voice, rate, noise) in enumerate(UTTERANCES):
        pcm = await synth_pcm16(phrase, voice, rate, noise)
        sess = vm.create_session(16000, cfg)
        texts = []
        t0 = time.perf_counter()
        for off in range(0, len(pcm), 8000):
            chunk = pcm[off : off + 8000]
            if len(chunk) % 2:
                chunk = chunk[:-1]
            if not chunk:
                continue
            r = sess.process_chunk(chunk)
            if r.is_final and r.text:
                texts.append(r.text)
        fin = sess.flush_final()
        if fin.text:
            texts.append(fin.text)
        proc_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(proc_ms)

        raw_tx = " ".join(texts).strip().lower()
        hit = all(tok in raw_tx for tok in crit_tokens)
        if hit:
            crit_hits += 1
        results.append(
            {
                "id": f"A{idx+1:03d}",
                "intended": phrase,
                "raw_vosk": raw_tx,
                "critical_tokens": crit_tokens,
                "critical_pass": hit,
                "noise": noise,
                "proc_ms": round(proc_ms, 2),
            }
        )

    Path("tests/audio_benchmark_100.json").write_text(
        json.dumps(
            {
                "model": vm.model_name,
                "total": len(results),
                "critical_accuracy_pct": round(100.0 * crit_hits / len(results), 1),
                "avg_proc_ms": round(statistics.mean(latencies), 2),
                "median_proc_ms": round(statistics.median(latencies), 2),
                "results": results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"Vosk 100-Audio Benchmark: {crit_hits}/{len(results)} "
        f"({100.0*crit_hits/len(results):.1f}%) | "
        f"avg={statistics.mean(latencies):.1f}ms, median={statistics.median(latencies):.1f}ms"
    )
    dg_key = os.getenv("DEEPGRAM_API_KEY", "").strip()
    print(f"Deepgram live key configured: {bool(dg_key)}")


if __name__ == "__main__":
    asyncio.run(main())
