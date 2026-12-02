"""Loopback-only health/readiness check; no proxy or cloud-provider probe."""
import argparse
import json
import time
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Health redirects are forbidden')


def check():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    results=[]
    for endpoint in ('health','ready'):
        with opener.open(f'http://127.0.0.1:8380/{endpoint}',timeout=2) as response:
            if response.status!=200:raise ValueError('Non-200 health response')
            raw=response.read(65537)
            if len(raw)>65536:raise ValueError('Oversized health response')
            results.append(json.loads(raw))
    health,ready=results
    if health.get('status')!='ok' or health.get('service')!='lisa-medicare-voicebot':raise ValueError('Unexpected service identity')
    if not (ready.get('ready') is True and ready.get('deepgram_key_configured') is True
            and ready.get('stt_model_loaded') is True
            and ready.get('stt_requested_provider')=='deepgram'
            and ready.get('stt_requested_model')=='nova-3'):
        raise ValueError('Application readiness fields failed')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--wait',type=float,default=0)
    args=parser.parse_args()
    if not 0<=args.wait<=90:parser.error('--wait must be between 0 and 90 seconds')
    deadline=time.monotonic()+args.wait
    while True:
        try:
            check();print('PASS: local application and model readiness; provider connectivity not tested');return 0
        except Exception:
            if time.monotonic()>=deadline:
                print('FAIL: local application/model readiness; inspect the service journal');return 1
            time.sleep(1)


if __name__=='__main__':raise SystemExit(main())
