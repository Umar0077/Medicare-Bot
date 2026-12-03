import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
import numpy as np

from scripts import telephone_acceptance as acceptance


class AcceptanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_mocked_closer_never_claims_deployed_transfer(self):
        report = await acceptance.mocked_contracts()
        self.assertEqual(report['checks'], 10)
        self.assertFalse(report['native_transfer_verified'])
        self.assertFalse(report['deployed_build_verified'])

    async def test_observer_requires_real_energy_and_quiet_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'output.sln'
            observer = acceptance.OutputObserver()
            path.write_bytes(bytes(320))
            observer.update(path, 1)
            self.assertFalse(observer.ready(10, False))
            with path.open('ab') as stream:
                stream.write(np.full(160, 1000, dtype='<i2').tobytes())
            observer.update(path, 2)
            self.assertTrue(observer.ready(2.31, True))
            self.assertFalse(observer.ready(2.31, False))
            self.assertTrue(observer.ready(3.3, False))
            self.assertFalse(observer.ready(3.3, True))

    async def test_protected_ports_and_dialplan_paths_rejected(self):
        for port in (8380, 9021, 9022, 9023):
            with self.assertRaises(ValueError):
                acceptance.private_config(Path('/tmp/private'), str(uuid4()), port)
        with self.assertRaises(ValueError):
            acceptance.private_config(Path('/tmp/unsafe,path'), str(uuid4()), 9024)

    async def test_silence_cannot_pass_audio_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'output.sln'
            path.write_bytes(bytes(3200))
            with self.assertRaises(AssertionError):
                acceptance.pcm_evidence(path)

    async def test_generated_config_is_private_and_has_no_production_includes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ticket = str(uuid4())
            # Windows temp paths differ; only bypass the Linux path grammar here.
            with patch.object(acceptance.re, 'fullmatch', return_value=True):
                acceptance.private_config(root, ticket, 9024)
            dialplan = (root/'extensions.conf').read_text()
            self.assertIn(f'AudioSocket({ticket},127.0.0.1:9024)', dialplan)
            self.assertIn('exten => 79791,1,Answer()', dialplan)
            self.assertIn('exten => 25003,1,Answer()', dialplan)
            self.assertNotIn('include', dialplan.lower())
            self.assertNotIn('Dial(', dialplan)
            modules = (root/'modules.conf').read_text()
            self.assertIn('autoload=no', modules)
            self.assertNotIn('chan_sip', modules)
            self.assertNotIn('chan_pjsip', modules)
            self.assertIn(f'astrundir => {root}/run', (root/'asterisk.conf').read_text())

    async def test_private_start_failure_still_revokes_own_ticket(self):
        ticket = str(uuid4())
        health = dict(ready=True, active_sessions=0, admissions=0, capacity={},
                      port=9024, call_control='mocked', stt='nova-3', voice='en-US-EmmaNeural',
                      rate='+20%', accepted=0, errors=0)
        requests = []
        async def control(request):
            requests.append(request)
            return {'uuid': ticket} if request['op'] == 'admit' else health.copy()
        report = {}
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(acceptance, 'control', side_effect=control), \
             patch.object(acceptance, 'synthesize', new_callable=AsyncMock, return_value=bytes(320)), \
             patch.object(acceptance, 'private_config'), \
             patch.object(acceptance.asyncio, 'create_subprocess_exec', side_effect=OSError('synthetic failure')):
            with self.assertRaises(RuntimeError):
                await acceptance.run_native(Path(folder), 'optout', report)
        self.assertIn({'op': 'revoke', 'uuid': ticket}, requests)
        self.assertNotIn(ticket, str(report))
        self.assertIn('gateway_session_count_or_error', report['cleanup_errors'])

    async def test_busy_gateway_refused_before_speech_or_admission(self):
        with patch.object(acceptance, 'control', new_callable=AsyncMock,
                          return_value={'ready': True, 'active_sessions': 1}) as control, \
             patch.object(acceptance, 'synthesize', new_callable=AsyncMock) as synth:
            with self.assertRaises(RuntimeError):
                await acceptance.run_native(Path('/tmp/unused'), 'optout', {})
            self.assertEqual(control.await_count, 1)
            synth.assert_not_awaited()

    async def test_wait_has_a_real_deadline(self):
        with self.assertRaises(TimeoutError):
            await acceptance.wait_until(AsyncMock(return_value=False), .01)


if __name__ == '__main__':
    unittest.main()
