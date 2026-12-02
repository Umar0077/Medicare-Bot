import asyncio
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from telephony.config import SimulationConfig
from telephony.capacity import Capacity
from telephony.registry import CallRegistry
from telephony.simulator import run_one,SyntheticSTT,FixtureTTSProvider
from telephony.diagnostics import SimulationFailure,SimulationTimeout
from telephony.audio import SpeechDecoder,AudioError
from telephony.preflight import validate_required_assets
import test_telephony_integration as integration


class StartupDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    def registry(self,config=None):
        cfg=config or SimulationConfig()
        return cfg,CallRegistry(Capacity(cfg))

    def released(self,registry):
        self.assertFalse(registry.entries)
        self.assertEqual(registry.capacity.snapshot(),dict(active=0,pending=0,providers=0,queued=0))

    async def test_wrong_model_filename_fails_before_session_or_provider_creation(self):
        from voicebot.smart_mic import MODEL_PATH
        cfg,registry=self.registry()
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            # Exactly the reported layout: genuine verified bytes, incorrect name.
            (directory/'silero_vad.onnx').write_bytes(MODEL_PATH.read_bytes())
            expected=directory/'silero_vad_v5.1.onnx'
            with patch('telephony.preflight.MODEL_PATH',expected),patch('telephony.simulator.services_for') as factory:
                with self.assertRaises(SimulationFailure) as caught:
                    await run_one(cfg,registry,scenario='handoff')
            factory.assert_not_called()
            self.assertEqual(caught.exception.report['reason'],'missing_required_asset')
            self.assertEqual(caught.exception.report['wait_stage'],'asset_preflight')
            self.released(registry)
            (directory/'silero_vad.onnx').rename(expected)
            with patch('telephony.preflight.MODEL_PATH',expected):
                self.assertEqual(validate_required_assets()['reason'],'verified')

    def test_mismatched_checksum_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'silero_vad_v5.1.onnx';path.write_bytes(b'not the pinned model')
            with patch('telephony.preflight.MODEL_PATH',path),self.assertRaises(SimulationFailure) as caught:
                validate_required_assets()
        self.assertEqual(caught.exception.report['reason'],'asset_checksum_mismatch')

    def test_unreadable_model_is_distinguished_from_missing(self):
        with patch.object(Path,'read_bytes',side_effect=PermissionError('synthetic permission failure')):
            with self.assertRaises(SimulationFailure) as caught:validate_required_assets()
        self.assertEqual(caught.exception.report['reason'],'unreadable_required_asset')

    async def test_model_constructor_error_is_reported_not_a_playback_timeout(self):
        cfg,registry=self.registry()
        with patch('telephony.simulator.SmartMicrophone',side_effect=RuntimeError('missing model token=synthetic-secret')):
            with self.assertRaises(SimulationFailure) as caught:
                await run_one(cfg,registry,scenario='handoff')
        report=caught.exception.report
        self.assertEqual(report['reason'],'microphone_initialization_failed')
        self.assertEqual(report['media']['completed'],0)
        self.assertTrue(report['readiness']['microphone']['started'])
        self.assertFalse(report['readiness']['microphone']['completed'])
        self.assertNotIn('synthetic-secret',str(report))
        self.released(registry)

    async def test_decode_failure_cannot_produce_completion(self):
        cfg,registry=self.registry()
        with patch.object(SpeechDecoder,'decode',side_effect=AudioError('synthetic corrupt WAV')):
            with self.assertRaises(SimulationFailure) as caught:
                await run_one(cfg,registry)
        report=caught.exception.report
        self.assertEqual(report['reason'],'technical_failure')
        self.assertGreater(report['media']['decode_failures'],0)
        self.assertEqual(report['media']['completed'],0)
        self.released(registry)

    async def test_provider_stall_retains_deadline_and_reports_stage(self):
        cfg,registry=self.registry(SimulationConfig(initialization_timeout=.05))
        async def stalled(client):await asyncio.Event().wait()
        with patch.object(SyntheticSTT,'connect',stalled):
            with self.assertRaises(SimulationTimeout) as caught:
                await run_one(cfg,registry)
        report=caught.exception.report
        self.assertEqual(report['wait_stage'],'stt_connected')
        self.assertEqual(report['reason'],'deadline_expired')
        self.assertEqual(report['limits']['initialization_timeout'],.05)
        self.assertEqual(report['media']['completed'],0)
        self.released(registry)


class ReadinessAndAcknowledgmentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=integration.TransportSafetyTests(methodName='runTest')
        await self.h.asyncSetUp()
    async def asyncTearDown(self):await self.h.asyncTearDown()

    async def test_error_snapshot_is_not_model_readiness(self):
        await self.h.t.send_event({'type':'state','stt_conn_status':'Connected','smart_microphone':{'error':'synthetic model failure'}})
        self.assertTrue(self.h.t.providers_ready)
        self.assertFalse(self.h.t.models_ready)

    async def test_completion_requires_real_decode_dispatch_and_drain(self):
        t=self.h.t;gate=asyncio.Event();original=t.playout.sink
        async def blocked_sink(*args):await gate.wait();await original(*args)
        t.playout.sink=blocked_sink
        await t.send_event({'type':'ctrl','action':'generation','generation_id':1})
        wav,_=await FixtureTTSProvider().synthesize('synthetic tone')
        await t.send_encoded_audio(wav,content_type='audio/wav',provider='synthetic_fixture',voice='SIM_TONE',generation_id=1)
        await t.send_event({'type':'ctrl','action':'audio_end','generation_id':1})
        await asyncio.sleep(.01)
        self.assertEqual(t.playout.completed,0);self.assertEqual(t.completion_enqueued,0)
        gate.set()
        message=await asyncio.wait_for(t.receive(),1)
        self.assertEqual((message.kind,message.generation_id),('playout_complete',1))
        self.assertEqual(t.playout.dispatched,5)
        self.assertEqual(t.playout.completed,1)
        self.assertEqual(t.completion_received,1)
        await t.send_event({'type':'ctrl','action':'audio_end','generation_id':1})
        self.assertTrue(t.incoming.empty())
