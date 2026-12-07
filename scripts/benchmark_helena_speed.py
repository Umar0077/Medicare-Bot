"""Compare provider speed using one fixed fictional phrase; no microphone capture."""
import asyncio
import io
import json
import os
import time
import wave
import argparse
import math
import statistics
from pathlib import Path
from voicebot.config import build_default_config_from_env
from voicebot.demo_tts import demo_configuration, HelenaTTSManager


async def main(performance_samples=0):
    cfg, _ = build_default_config_from_env()
    cfg, profiles = demo_configuration(cfg, os.getenv('DEEPGRAM_TTS_API_KEY') or cfg.stt.deepgram_api_key, fallback=False)
    folder = Path('scratch/helena-speed')
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    manager = HelenaTTSManager(cfg.tts, profiles)
    try:
        for speed in ([1.15]*performance_samples if performance_samples else (1.0, 1.15)):
            manager.speed = speed
            started = time.perf_counter()
            try:
                result = await manager.synthesize(cfg.format_greeting(), allow_cache=False)
                with wave.open(io.BytesIO(result.audio_bytes)) as wav:
                    duration = wav.getnframes() / wav.getframerate()
                (folder / f'helena-{speed}.wav').write_bytes(result.audio_bytes)
                rows.append(dict(speed=speed, audio_seconds=round(duration, 3),
                    first_byte_ms=round(result.first_byte_latency_ms,2) if result.first_byte_latency_ms is not None else None,
                    first_playable_ms=round(result.first_audio_latency_ms, 2),
                    total_ms=round((time.perf_counter()-started)*1000, 2), status='generated_listening_pending'))
            except Exception as exc:
                rows.append(dict(speed=speed, status='failed', error_type=type(exc).__name__, failure=manager.last_failure))
    finally:
        await manager.close()
    if not performance_samples:
        (folder / 'measurements.json').write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows, indent=2))
    if performance_samples:
        values=sorted(r['first_playable_ms'] for r in rows if r['status']=='generated_listening_pending')
        summary={'requested':performance_samples,'succeeded':len(values),'scope':'provider first playable only; not microphone end-to-end',
            'median_ms':statistics.median(values) if values else None,
            'p95_ms':values[math.ceil(.95*len(values))-1] if values else None}
        (folder/'performance.json').write_text(json.dumps({'samples':rows,'summary':summary},indent=2))
        print(json.dumps(summary))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--performance-samples',type=int,choices=range(1,21),default=0)
    asyncio.run(main(parser.parse_args().performance_samples))
