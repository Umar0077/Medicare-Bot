"""Shared async browser endpoint, synthetic providers; no microphone/room claims."""
import asyncio
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_phase8_realtime as fixture


class DemoListeningTests(unittest.IsolatedAsyncioTestCase):
    async def run_case(self, demo, interrupt=False):
        original=fixture.CampaignConfig
        harness=fixture.RealtimeTests('test_user_first_silent')
        with patch.object(fixture,'CampaignConfig',side_effect=lambda **kw:replace(original(**kw),natural_demo=demo)):
            await harness.asyncSetUp()
        try:
            await harness.ws.send({'type':'config','interactionMode':'full_duplex'})
            await harness.ws.send('hello')
            await harness.wait(lambda:any(e.get('action')=='audio_end' for e in harness.ws.events))
            if demo:
                self.assertEqual(harness.tts.calls[-1], harness.bots()[-1])
                self.assertEqual(fixture.main._generic_prewarm_phrases(fixture.main.campaign_store.get()), [])
            gen=harness.state()['generation_id']
            await harness.ws.send({'type':'playback_started','generation_id':gen,'browser_ms':1})
            await asyncio.sleep(.03)
            resets=[]
            harness.dg[-1].reset_turn_buffers=lambda:resets.append('reset')
            event_start=len(harness.ws.events)
            await harness.dg[-1].emit('No thank you' if interrupt else 'I',False)
            if not interrupt:
                await harness.ws.send({'type':'playback_done','generation_id':gen})
            await harness.wait(lambda:any(e.get('action')=='listening' for e in harness.ws.events[event_start:]))
            self.assertEqual(len(resets),0 if demo else 1)
            before=harness.dg[-1].audio_count
            for _ in range(3):await harness.ws.incoming.put({'bytes':bytes(1600)})
            await harness.wait(lambda:harness.dg[-1].audio_count>=before+3)
            if demo:
                self.assertGreater(harness.state()['demo_diagnostics']['interim_events'],0)
            if interrupt:
                await harness.dg[-1].emit('No thank you')
                await harness.wait(lambda:any(e.get('action')=='audio_end' and e.get('generation_id')!=gen for e in harness.ws.events))
                await harness.ws.send({'type':'playback_done','generation_id':harness.state()['generation_id']})
                await harness.wait(lambda:any(e.get('final_outcome')=='NOT_INTERESTED' for e in harness.ws.events))
        finally:
            await harness.asyncTearDown()

    async def test_demo_retains_short_interim_at_playback_end(self):await self.run_case(True)
    async def test_legacy_behavior_is_unchanged(self):await self.run_case(False)
    async def test_demo_barge_in_retains_provider_and_respects_refusal(self):await self.run_case(True,True)

if __name__=='__main__':unittest.main()
