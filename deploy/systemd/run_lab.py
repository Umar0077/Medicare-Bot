"""Dedicated systemd entry point; no effect on normal browser/CLI entry points."""
import argparse
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
LOCKED={'STT_PROVIDER':'deepgram','STT_MODEL':'nova-3','STT_STRICT_DEEPGRAM':'true',
        'TTS_PROVIDER':'edge_tts','TTS_VOICE_ID':'en-US-EmmaNeural',
        'TTS_FALLBACK_VOICE':'en-US-EmmaNeural','TTS_SPEAKING_RATE':'+20%',
        'TELEPHONY_MODE':'simulation','TELEPHONY_ENABLED':'false','AMI_ENABLED':'false',
        'VICIDIAL_ENABLED':'false','TELEPHONY_ALLOW_LIVE_CONTROL':'false'}


def configure(root=ROOT,environ=None):
    env=os.environ if environ is None else environ
    if (root/'.env').exists():
        raise ValueError('Project .env must be archived outside the service working directory; use systemd configuration.')
    for key,value in LOCKED.items():
        if env.get(key,value)!=value:raise ValueError(f'Unsupported lab setting: {key}')
    directory=env.get('CREDENTIALS_DIRECTORY')
    if not directory:raise ValueError('systemd CREDENTIALS_DIRECTORY is required')
    credentials={}
    for filename,key,required in [('deepgram','DEEPGRAM_API_KEY',True),
                                  ('campaign_admin','CAMPAIGN_ADMIN_TOKEN',True),
                                  ('openrouter','OPENROUTER_API_KEY',False)]:
        try:
            with (Path(directory)/filename).open('rb') as stream:data=stream.read(8193)
        except OSError:raise ValueError(f'Missing or unreadable credential: {filename}') from None
        if len(data)>8192:raise ValueError(f'Oversized credential: {filename}')
        try:value=data.decode('utf-8').strip()
        except UnicodeError:raise ValueError(f'Invalid credential encoding: {filename}') from None
        if '\n' in value or '\r' in value or '\x00' in value or (required and not value):
            raise ValueError(f'Invalid or empty credential: {filename}')
        if value.startswith(('REPLACE_','<')):raise ValueError(f'Placeholder credential: {filename}')
        credentials[key]=value
    # Existing code consumes environment variables. Never place values in argv/logs.
    env.update(LOCKED);env.update(credentials)


def validate_models():
    import numpy as np
    from telephony.preflight import validate_required_assets
    from voicebot.smart_mic import SileroVAD
    from voicebot.audio_enhancement import GTCRNEnhancer
    from voicebot.stt import VoskModelManager
    validate_required_assets()
    SileroVAD().probability(np.zeros(512,np.float32))
    wet,_=GTCRNEnhancer().process(np.zeros(512,np.float32))
    if not np.isfinite(wet).all():raise ValueError('GTCRN startup inference failed')
    if VoskModelManager().model is None:raise ValueError('Required local Vosk model could not load')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    try:
        if sys.platform!='linux' or os.geteuid()==0:raise ValueError('Run under the dedicated non-root Linux service account')
        if sys.version_info[:2]!=(3,12):raise ValueError('Python 3.12 is required; validated target is 3.12.14')
        os.chdir(ROOT)
        configure()
        validate_models()
    except Exception as exc:
        # Exception text from libraries may contain credentials; print only our
        # known validation messages, otherwise the type and an offline check hint.
        message=str(exc) if type(exc) is ValueError else f'{type(exc).__name__}; check required model paths/checksums and permissions'
        print(f'Lab startup validation failed: {message}',file=sys.stderr)
        return 78
    print('Lab startup validation passed; external telephony disabled',flush=True)
    if args.check:return 0
    import uvicorn
    uvicorn.run('main:app',host='127.0.0.1',port=8380,workers=1,
                proxy_headers=False,access_log=False,limit_concurrency=16,
                timeout_graceful_shutdown=30)
    return 0


if __name__=='__main__':raise SystemExit(main())
