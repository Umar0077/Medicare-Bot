import asyncio
import unittest
from unittest.mock import patch
import test_phase9_microphone as helpers
from voicebot.models import SessionContext,ConversationState
from voicebot.config import CampaignConfig
from voicebot.state_machine import ConversationEngine

class BotFirstEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=helpers.EndpointTests();await self.h.asyncSetUp()
    async def asyncTearDown(self):await self.h.asyncTearDown()
    async def audio(self,p,count):
        self.h.vad.p=p; before=self.h.microphone.bytes_received
        await self.h.ws.incoming.put({'bytes':bytes(1024*count)})
        await self.h.wait(lambda:self.h.microphone.bytes_received>=before+1024*count)
        await asyncio.sleep(.03)
    def bots(self):return [e for e in self.h.ws.events if e.get('speaker')=='bot']
    async def configure(self,mode='bot_first'):
        await self.h.ws.send({'type':'config','initiationMode':mode,'sampleRate':16000})
        await asyncio.sleep(.06)
    async def ready(self,epoch=0):
        await self.h.ws.send({'type':'startup_ready','sessionEpoch':epoch,'microphoneReady':True,'playbackReady':True})
    async def finish(self):
        await self.h.wait(lambda:any(e.get('action')=='audio_end' for e in self.h.ws.events))
        gen=[e['generation_id'] for e in self.h.ws.events if e.get('action')=='audio_end'][-1]
        await self.h.ws.send({'type':'playback_done','generation_id':gen})
        await asyncio.sleep(.1)
    async def test_all_readiness_conditions_then_exactly_one_intro(self):
        await self.configure();await self.ready();await asyncio.sleep(.1)
        self.assertFalse(self.bots()) # no local microphone initialization yet
        await self.audio(.01,4)
        await self.h.wait(lambda:len(self.bots())==1)
        self.assertIn('automated',self.bots()[0]['text'].lower())
        await self.ready();await self.configure();await self.ready()
        await asyncio.sleep(.2);self.assertEqual(len(self.bots()),1)
    async def test_playback_readiness_cannot_be_skipped(self):
        await self.configure();await self.audio(.95,8)
        await self.h.ws.send({'type':'startup_ready','sessionEpoch':0,'microphoneReady':True,'playbackReady':False})
        await asyncio.sleep(.15);self.assertFalse(self.bots());self.assertFalse(self.h.dg[-1].wire)
        await self.ready();await self.h.wait(lambda:len(self.bots())==1)
    async def test_stt_connection_must_finish_before_introduction(self):
        release=asyncio.Event();original=self.h.main.create_deepgram_client
        def factory(*a,**kw):
            client=original(*a,**kw);connect=client.connect
            async def delayed():await release.wait();return await connect()
            client.connect=delayed;return client
        with patch.object(self.h.main,'create_deepgram_client',factory):
            await self.h.ws.send({'type':'config','initiationMode':'bot_first','endpointingMs':460})
            await asyncio.sleep(.04);await self.ready();await self.audio(.01,4)
            await asyncio.sleep(.1);self.assertFalse(self.bots())
            release.set();await self.h.wait(lambda:len(self.bots())==1)
    async def test_user_first_remains_silent_even_when_ready(self):
        await self.configure('user_first');await self.ready();await self.audio(.01,4)
        await asyncio.sleep(.2);self.assertFalse(self.bots())
        await self.h.dg[-1].emit('Hello.');await self.h.wait(lambda:len(self.bots())==1)
    async def test_reset_rejects_stale_readiness_and_greets_once_for_new_epoch(self):
        await self.configure();await self.ready();await self.audio(.01,4)
        await self.h.wait(lambda:len(self.bots())==1)
        await self.h.ws.send({'type':'control','action':'reset'});await asyncio.sleep(.06)
        await self.ready(0);await self.audio(.01,4);await asyncio.sleep(.15)
        self.assertEqual(len(self.bots()),1)
        await self.ready(1);await self.h.wait(lambda:len(self.bots())==2)
        await self.ready(1);await asyncio.sleep(.1);self.assertEqual(len(self.bots()),2)
    async def test_reset_cancels_introduction_before_first_audio(self):
        self.h.main.tts_manager.delay=.5
        await self.configure();await self.ready();await self.audio(.01,4)
        await asyncio.sleep(.04);await self.h.ws.send({'type':'control','action':'reset'})
        await asyncio.sleep(.6);self.assertFalse(self.bots())
        await self.ready(1);await self.audio(.01,4);await self.h.wait(lambda:len(self.bots())==1)
    async def test_provider_reconnect_cannot_repeat_introduction(self):
        await self.configure();await self.ready();await self.audio(.01,4)
        await self.h.wait(lambda:len(self.bots())==1);await self.finish()
        previous=len(self.h.dg)
        await self.h.ws.send({'type':'config','initiationMode':'bot_first','endpointingMs':450})
        await self.h.wait(lambda:len(self.h.dg)>previous and self.h.dg[-1].connected)
        await self.ready();await asyncio.sleep(.15);self.assertEqual(len(self.bots()),1)
    async def test_intro_echo_is_not_forwarded(self):
        await self.configure();await self.ready();await self.audio(.01,4)
        await self.h.wait(lambda:len(self.bots())==1)
        await self.audio(.99,20)
        self.assertEqual(len(self.h.dg[-1].wire),0)
    async def test_batch_prewarm_cannot_block_greeting(self):
        async def blocked(*a,**kw):await asyncio.Event().wait()
        with patch.object(self.h.main,'_precache_static_phrases',blocked):
            await self.configure();await self.ready();await self.audio(.01,4)
            await self.h.wait(lambda:len(self.bots())==1)

class BotFirstContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_contextual_greeting_identity_repeat_and_stop(self):
        for text in ('Hello.','Who is this?','I did not hear you. Please repeat.','Stop calling me.'):
            engine=ConversationEngine();ctx=SessionContext(client_id='synthetic',campaign_snapshot=CampaignConfig())
            first=engine.start_session(ctx,ctx.campaign_snapshot,user_first=False)
            result=await engine.handle_turn(ctx,text)
            self.assertNotEqual(result.response_text,first.response_text)
            if text.startswith('Stop'):
                self.assertTrue(ctx.dnc_suppressed)
            else:
                self.assertFalse(ctx.permission_to_continue)
                self.assertNotEqual(ctx.state,ConversationState.AGE_QUESTION)

if __name__=='__main__':unittest.main()
