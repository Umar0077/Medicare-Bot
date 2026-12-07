"""Authorized fictional speech only; save preview and measured provider latency locally."""
import asyncio
import json
from pathlib import Path
import time
import os
import argparse
import httpx
from voicebot.config import build_default_config_from_env
from voicebot.demo_tts import demo_configuration, HelenaTTSManager


async def main(check_fallback=False):
    cfg, _ = build_default_config_from_env()
    cfg, profiles = demo_configuration(cfg, os.getenv('DEEPGRAM_TTS_API_KEY') or cfg.stt.deepgram_api_key, fallback=False)
    manager = HelenaTTSManager(cfg.tts, profiles)
    folder = Path('scratch/helena-preview')
    folder.mkdir(parents=True, exist_ok=True)
    measurements=[]
    try:
        for index, text in enumerate((cfg.format_greeting(),
            'Thanks for confirming. Do you have Medicare Part A or Part B?',
            "I understand. I'll end this conversation. Take care.")):
            started=time.perf_counter()
            try:
                result=await manager.synthesize(text, allow_cache=False)
                (folder/f'helena-{index+1}.wav').write_bytes(result.audio_bytes)
                measurements.append({'phrase':index+1,'provider':result.provider_used,
                    'first_playable_ms':round(result.first_audio_latency_ms,2),
                    'total_ms':round((time.perf_counter()-started)*1000,2),
                    'bytes':len(result.audio_bytes),'status':'generated_not_listening_verified'})
            except Exception as exc:
                measurements.append({'phrase':index+1,'status':'failed','error_type':type(exc).__name__,
                                     'provider_failure':manager.last_failure})
    finally:
        await manager.close()
    (folder/'measurements.json').write_text(json.dumps(measurements,indent=2))
    print(json.dumps(measurements,indent=2))
    if check_fallback:
        cfg, profiles = demo_configuration(cfg, cfg.tts.api_key, fallback=True)
        transport=httpx.MockTransport(lambda request:httpx.Response(503))
        manager=HelenaTTSManager(cfg.tts,profiles,client_factory=lambda **kw:httpx.AsyncClient(transport=transport,**kw))
        try:
            result=await manager.synthesize('Sure, no problem. Take your time.',allow_cache=False)
            (folder/'edge-fallback.mp3').write_bytes(result.audio_bytes)
            report={'primary_failure':'injected_http_503','actual_fallback_provider':result.provider_used,
                    'fallback_used':result.fallback_used,'first_audio_ms':result.first_audio_latency_ms}
            (folder/'fallback.json').write_text(json.dumps(report,indent=2))
            print(json.dumps(report))
        finally:
            await manager.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--check-fallback',action='store_true')
    asyncio.run(main(parser.parse_args().check_fallback))
