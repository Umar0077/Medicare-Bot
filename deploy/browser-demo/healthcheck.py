"""Loopback HTTP readiness only; does not exercise cloud providers or place calls."""
import argparse
import json
import time
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('redirect_forbidden')


def check():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    data={}
    for path in ('health','ready','demo-runtime','test'):
        with opener.open('http://127.0.0.1:8381/'+path,timeout=2) as response:
            raw=response.read(524289)
            if response.status!=200 or len(raw)>524288:raise ValueError('invalid_http_response')
            data[path]=raw.decode() if path=='test' else json.loads(raw)
    if data['health'].get('status')!='ok':raise ValueError('health_not_ok')
    ready=data['ready'];identity=data['demo-runtime']
    if not (ready.get('ready') and ready.get('stt_model_loaded') and ready.get('deepgram_key_configured')):
        raise ValueError('models_or_key_not_ready')
    if ready.get('stt_requested_provider')!='deepgram' or ready.get('stt_requested_model')!='nova-3':
        raise ValueError('unexpected_stt')
    if identity!={'project':'voicebot','bot':'Lisa','runtime':'internal-browser-demo',
                 'tts_model':'aura-2-helena-en','tts_speed':1.15,'telephony_enabled':False}:
        raise ValueError('unexpected_runtime_identity')
    if 'lisaHelenaDemo' not in data['test']:raise ValueError('demo_page_missing')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--wait',type=int,choices=range(91),default=0)
    deadline=time.monotonic()+parser.parse_args().wait
    while True:
        try:
            check();print('PASS: voicebot browser HTTP readiness; no cloud/physical acceptance claim');break
        except Exception:
            if time.monotonic()>=deadline:raise SystemExit('FAIL: browser HTTP readiness')
            time.sleep(1)
