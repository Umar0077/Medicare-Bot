"""voicebot internal browser runtime; Lisa is the bot, Helena is the voice."""
import argparse
import importlib.util
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCKED = {'LISA_INTERNAL_DEMO':'helena', 'STT_PROVIDER':'deepgram', 'STT_MODEL':'nova-3',
          'STT_STRICT_DEEPGRAM':'true', 'TELEPHONY_MODE':'simulation',
          'TELEPHONY_ENABLED':'false', 'AMI_ENABLED':'false', 'VICIDIAL_ENABLED':'false',
          'TELEPHONY_ALLOW_LIVE_CONTROL':'false'}


def configure_service(root=ROOT, environ=None):
    env = os.environ if environ is None else environ
    if (root/'.env').exists():
        raise ValueError('service_release_must_not_contain_dotenv')
    for key,value in LOCKED.items():
        if env.get(key,value)!=value:raise ValueError('unsupported_setting:'+key)
    directory=env.get('CREDENTIALS_DIRECTORY')
    if not directory:raise ValueError('missing_credentials_directory')
    loaded={}
    for name,key in [('deepgram','DEEPGRAM_API_KEY'),('deepgram_tts','DEEPGRAM_TTS_API_KEY'),
                     ('campaign_admin','CAMPAIGN_ADMIN_TOKEN')]:
        try:
            with (Path(directory)/name).open('rb') as stream:data=stream.read(8193)
        except OSError:raise ValueError('unreadable_credential:'+name) from None
        try:value=data.decode('utf-8').strip()
        except UnicodeError:raise ValueError('invalid_credential_encoding:'+name) from None
        if not value or len(data)>8192 or any(c in value for c in '\r\n\x00'):
            raise ValueError('invalid_credential:'+name)
        loaded[key]=value
    env.update(LOCKED);env.update(loaded)
    # This isolated demo uses the existing deterministic conversation path.
    env['OPENROUTER_API_KEY']=''


def validate_models():
    # Reuse read-only asset checks/inference; do not run the old entry point.
    spec=importlib.util.spec_from_file_location('voicebot_asset_validation',ROOT/'deploy/systemd/run_lab.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.validate_models()


def build_app():
    os.environ['LISA_INTERNAL_DEMO']='helena'
    import main as application
    if not application.demo_enabled:raise ValueError('application_imported_before_demo_configuration')
    async def runtime_identity():
        return {'project':'voicebot','bot':'Lisa','runtime':'internal-browser-demo',
                'tts_model':application.tts_manager._config.model,
                'tts_speed':application.tts_manager.speed,'telephony_enabled':False}
    application.app.add_api_route('/demo-runtime',runtime_identity,methods=['GET'])
    return application.app


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--service',action='store_true')
    parser.add_argument('--check',action='store_true');args=parser.parse_args()
    os.chdir(ROOT)
    stage='configuration'
    try:
        if args.service:
            if sys.platform!='linux' or os.geteuid()==0:raise ValueError('dedicated_non_root_linux_account_required')
            if sys.version_info[:2]!=(3,12):raise ValueError('python_3_12_required')
            configure_service()
            stage='models'
            validate_models()
        else:
            os.environ.update(LOCKED)
        stage='application_import'
        app=build_app()
    except Exception as exc:
        # Never print provider/library exception bodies or credential paths/values.
        detail=str(exc) if stage=='configuration' and type(exc) is ValueError else type(exc).__name__
        print('voicebot demo startup validation failed: stage='+stage+' reason='+detail,file=sys.stderr)
        return 78
    if args.check:
        print('PASS: voicebot demo imports/configuration; no provider connection tested')
        return 0
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8381,workers=1,proxy_headers=False,
                access_log=False,limit_concurrency=16,timeout_graceful_shutdown=30)
    return 0


if __name__=='__main__':raise SystemExit(main())
