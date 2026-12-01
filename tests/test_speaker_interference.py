import asyncio
import unittest
import numpy as np
from voicebot.smart_mic import SmartMicrophone,pipeline_settings
import test_phase9_microphone as helpers

class ManualGateTests(unittest.TestCase):
    def test_hold_admits_quiet_speech_without_probability_or_energy_rejection(self):
        v=helpers.FixedVAD();v.p=.01
        mic=SmartMicrophone(pipeline_settings(push_to_talk=True),v)
        held=np.full(512,1,dtype='<i2').tobytes()
        self.assertEqual(mic.process(held,ptt_pressed=False),[])
        actions=mic.process(held,ptt_pressed=True)
        self.assertEqual([a.kind for a in actions],['start','audio'])
        self.assertEqual(actions[-1].pcm,held)
    def test_release_preserves_partial_frame_and_never_includes_following_speaker(self):
        v=helpers.FixedVAD();v.p=.99
        mic=SmartMicrophone(pipeline_settings(push_to_talk=True),v)
        held=np.full(700,111,dtype='<i2').tobytes()
        first=mic.process(held,ptt_pressed=True)
        end=mic.process(np.full(512,999,dtype='<i2').tobytes(),ptt_pressed=False)
        pcm=b''.join(a.pcm for a in first+end if a.kind=='audio')
        self.assertEqual(pcm[:len(held)],held)
        self.assertFalse(any(pcm[len(held):]))
        self.assertEqual(sum(a.kind=='end' for a in end),1)
        self.assertEqual(mic.process(b'',ptt_pressed=False),[])
    def test_release_without_capture_finalizes_and_hold_does_not_auto_end(self):
        v=helpers.FixedVAD();v.p=0
        mic=SmartMicrophone(pipeline_settings(push_to_talk=True),v)
        self.assertFalse(any(a.kind=='end' for a in mic.process(bytes(512*2*30),ptt_pressed=True)))
        self.assertEqual([a.kind for a in mic.process(b'',ptt_pressed=False)],['audio','end'])
    def test_overlap_is_not_claimed_to_be_separated(self):
        v=helpers.FixedVAD();v.p=.99
        mic=SmartMicrophone(pipeline_settings(push_to_talk=True),v)
        mixture=(np.sin(np.arange(512)*.2)*400+np.cos(np.arange(512)*.3)*900).astype('<i2').tobytes()
        forwarded=b''.join(a.pcm for a in mic.process(mixture,ptt_pressed=True) if a.kind=='audio')
        self.assertEqual(forwarded,mixture)

class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=helpers.EndpointTests();await self.h.asyncSetUp()
        await self.h.ws.send({'type':'smart_mic','reviewSpeech':True})
        await asyncio.sleep(.04)
    async def asyncTearDown(self):await self.h.asyncTearDown()
    def pending(self):return [e for e in self.h.ws.events if e.get('type')=='speech_review' and e.get('text')][-1]
    async def test_mixed_answer_held_whole_without_engine_advance_and_retry_clarifies(self):
        await self.h.dg[-1].emit('Yes, I agree. Stir the soup and add carrots.')
        await self.h.wait(lambda:any(e.get('type')=='speech_review' and e.get('text') for e in self.h.ws.events))
        await asyncio.sleep(.2)
        self.assertFalse(any(e.get('speaker')=='bot' for e in self.h.ws.events))
        self.assertEqual(self.pending()['text'],'Yes, I agree. Stir the soup and add carrots.')
        await self.h.ws.send({'type':'speech_review','action':'retry','revision':self.pending()['revision']})
        await self.h.wait(lambda:any(e.get('speaker')=='bot' for e in self.h.ws.events))
        self.assertTrue(any('repeat your answer' in e.get('text','') for e in self.h.ws.events if e.get('speaker')=='bot'))
        self.assertFalse(any(e.get('speaker')=='user' for e in self.h.ws.events))
    async def test_explicit_review_accepts_once_and_stale_revision_cannot_accept_more(self):
        await self.h.dg[-1].emit('Hello.')
        await self.h.wait(lambda:any(e.get('type')=='speech_review' and e.get('text') for e in self.h.ws.events))
        rev=self.pending()['revision']
        await self.h.ws.send({'type':'speech_review','action':'accept','revision':rev})
        await self.h.wait(lambda:any(e.get('speaker')=='bot' for e in self.h.ws.events))
        await self.h.ws.send({'type':'speech_review','action':'accept','revision':rev})
        await asyncio.sleep(.05)
        self.assertEqual(sum(e.get('speaker')=='user' for e in self.h.ws.events),1)
    async def test_stop_bypasses_review(self):
        await self.h.dg[-1].emit('Stop calling me.')
        await self.h.wait(lambda:any(e.get('speaker')=='bot' for e in self.h.ws.events))
        self.assertFalse(any(e.get('type')=='speech_review' and e.get('text') for e in self.h.ws.events))
    async def test_disable_discards_unreviewed_text(self):
        await self.h.dg[-1].emit('Yes, put the soup on the stove.')
        await self.h.wait(lambda:any(e.get('type')=='speech_review' and e.get('text') for e in self.h.ws.events))
        rev=self.pending()['revision']
        await self.h.ws.send({'type':'smart_mic','reviewSpeech':False})
        await self.h.ws.send({'type':'speech_review','action':'accept','revision':rev})
        await asyncio.sleep(.2)
        self.assertFalse(any(e.get('speaker')=='user' for e in self.h.ws.events))
    async def test_release_control_flushes_queued_audio_without_more_capture(self):
        await self.h.ws.send({'type':'smart_mic','pushToTalk':True,'pttPressed':True})
        await asyncio.sleep(.04)
        await self.h.audio(.01,4)
        await self.h.ws.send({'type':'smart_mic','pttPressed':False})
        await self.h.wait(lambda:any(k=='finalize' for k,_ in self.h.dg[-1].wire))
        self.assertEqual(sum(k=='finalize' for k,_ in self.h.dg[-1].wire),1)

if __name__=='__main__':unittest.main()
