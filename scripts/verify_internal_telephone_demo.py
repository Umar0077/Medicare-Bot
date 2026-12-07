"""Run fictional loopback acceptance; no server credentials, SIP or dialer calls."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import unittest


class EvidenceResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = []
        self.began = {}

    def startTest(self, test):
        self.began[test.id()] = time.monotonic()
        super().startTest(test)

    def record(self, test, status):
        self.cases.append({'test': test.id(), 'status': status,
                          'seconds': round(time.monotonic()-self.began[test.id()], 3),
                          'evidence': getattr(test, 'evidence', {})})

    def addSuccess(self, test):
        self.record(test, 'PASS'); super().addSuccess(test)

    def addFailure(self, test, err):
        self.record(test, 'FAIL'); super().addFailure(test, err)

    def addError(self, test, err):
        self.record(test, 'ERROR'); super().addError(test, err)

    def addSkip(self, test, reason):
        self.record(test, 'NOT_RUN'); super().addSkip(test, reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--real-deadline', action='store_true', help='Include one full 90-second stalled-provider test')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    if args.real_deadline:
        os.environ['LISA_VERIFY_REAL_DEADLINE'] = '1'
    path = args.report or root/'scratch'/('internal-telephone-demo-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    if path.exists():
        parser.error('Choose a fresh report path; existing evidence is never overwritten.')
    suite = unittest.defaultTestLoader.loadTestsFromName('tests.test_internal_telephone_demo')
    result = unittest.TextTestRunner(verbosity=2, resultclass=EvidenceResult).run(suite)
    report = {'status': 'PASS_LOCAL_SIMULATION' if result.wasSuccessful() else 'FAIL',
              'tests_run': result.testsRun, 'not_run': len(result.skipped),
              'mode': 'fictional_dialogue_and_loopback_pcm',
              'speech_evidence': 'scripted STT callbacks and synthetic tone TTS; not acoustic recognition',
              'provider_configuration': {'stt': 'nova-3', 'tts': 'aura-2-helena-en', 'speed': 1.15},
              'native_sip_verified': False, 'vicidial_connection_verified': False,
              'live_control_enabled': False, 'cases': result.cases}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
    print('Local acceptance report:', path)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
