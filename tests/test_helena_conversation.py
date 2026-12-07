"""Demo-only introduction, question ownership and deterministic progression."""
import unittest
from voicebot.config import CampaignConfig
from voicebot.demo_tts import demo_configuration
from voicebot.models import SessionContext, ConversationState as State
from voicebot.state_machine import ConversationEngine


INTRO = 'Hi, this is Lisa, your AI assistant with Low Insurance Cost Medicare. How are you today?'


class DemoConversationTests(unittest.IsolatedAsyncioTestCase):
    def start(self, user_first=False):
        self.cfg,_=demo_configuration(CampaignConfig(),'fictional-key')
        self.engine=ConversationEngine()
        self.ctx=SessionContext(client_id='fictional-demo')
        return self.engine.start_session(self.ctx,self.cfg,user_first=user_first)

    async def test_exact_intro_both_modes(self):
        self.assertEqual(self.start().response_text,INTRO)
        self.assertEqual(self.start(True).response_text,'')
        result=await self.engine.handle_turn(self.ctx,'hello')
        self.assertEqual(result.response_text,INTRO)

    async def test_permission_after_fallback_is_not_asked_again(self):
        for first in ('hello','purple umbrellas','why are you calling?','who are you?',"I can't hear you"):
            self.start()
            offered=await self.engine.handle_turn(self.ctx,first)
            self.assertEqual(offered.new_state,State.WAITING_GREETING_RESPONSE,first)
            self.assertTrue(self.ctx.purpose_confirmed,first)
            self.assertFalse(self.ctx.permission_to_continue,first)
            result=await self.engine.handle_turn(self.ctx,'yes')
            self.assertEqual(result.new_state,State.MEDICARE_QUESTION,first)
            self.assertTrue(self.ctx.permission_to_continue)
            self.assertIn(self.cfg.medicare_question,result.response_text)
            self.assertNotIn('okay if I ask',result.response_text)
            self.assertIsNone(result.signal)

    async def test_greeting_yes_does_not_invent_permission(self):
        self.start()
        await self.engine.handle_turn(self.ctx,"I'm good")
        self.assertFalse(self.ctx.permission_to_continue)
        await self.engine.handle_turn(self.ctx,'yes')
        self.assertEqual(self.ctx.state,State.MEDICARE_QUESTION)
        result=await self.engine.handle_turn(self.ctx,'I have both Part A and Part B')
        self.assertEqual(self.ctx.state,State.AGE_QUESTION)
        self.assertIsNone(result.signal)
        self.assertIsNone(self.ctx.age)

    async def test_repeat_question_does_not_change_state_or_grant_permission(self):
        self.start()
        for _ in range(7):
            result=await self.engine.handle_turn(self.ctx,'please repeat the question')
            self.assertEqual(result.response_text,'How are you today?')
            self.assertEqual(result.new_state,State.WAITING_GREETING_RESPONSE)
            self.assertFalse(self.ctx.permission_to_continue)
        await self.engine.handle_turn(self.ctx,"I'm good")
        permission=self.ctx.last_bot_utterance.split('. ')[-1]
        result=await self.engine.handle_turn(self.ctx,'please repeat the question')
        self.assertEqual(result.response_text,permission)
        await self.engine.handle_turn(self.ctx,'yes')
        for _ in range(2):
            result=await self.engine.handle_turn(self.ctx,'please repeat the question')
            self.assertEqual(result.response_text,self.cfg.medicare_question)
            self.assertEqual(result.new_state,State.MEDICARE_QUESTION)

    async def test_uncertain_answer_requires_clarification(self):
        self.start()
        await self.engine.handle_turn(self.ctx,'hello')
        result=await self.engine.handle_turn(self.ctx,'maybe')
        self.assertFalse(self.ctx.permission_to_continue)
        self.assertEqual(result.new_state,State.WAITING_GREETING_RESPONSE)
        await self.engine.handle_turn(self.ctx,'yes')
        result=await self.engine.handle_turn(self.ctx,"I'm not sure")
        self.assertIn(result.new_state,{State.MEDICARE_QUESTION,State.MEDICARE_CLARIFICATION})
        self.assertNotEqual(result.new_state,State.AGE_QUESTION)
        self.assertIsNone(result.signal)

    async def test_repeat_after_purpose_and_short_acknowledgments(self):
        self.start()
        await self.engine.handle_turn(self.ctx,'why are you calling?')
        result=await self.engine.handle_turn(self.ctx,'please repeat the question')
        self.assertEqual(result.response_text,'Is it okay if I ask you a couple of Medicare-related questions?')
        self.assertFalse(self.ctx.permission_to_continue)
        from voicebot.response_generator import NaturalResponseGenerator
        nlg=NaturalResponseGenerator()
        allowed={'Okay, got it.','Alright, thank you.','Thanks for confirming.','I understand.'}
        for category in ('coverage','age','permission','correction'):
            first=nlg.select_acknowledgment(self.ctx,category,'yes')
            second=nlg.select_acknowledgment(self.ctx,category,'yes')
            self.assertIn(first,allowed)
            self.assertIn(second,allowed)
            self.assertNotEqual(first,second)

    async def test_fallback_wording_and_no_repeated_disclosure(self):
        for opening in ('hello',"I'm good",'why are you calling?','who are you?','I have Medicare Part A'):
            self.start(True)
            result=await self.engine.handle_turn(self.ctx,opening)
            self.assertNotIn('automated assistant',result.response_text)
            self.assertIn('your AI assistant',result.response_text)
        self.start()
        result=await self.engine.handle_turn(self.ctx,'hello')
        self.assertNotIn('AI assistant',result.response_text)

    async def test_stop_precedence_and_legacy_defaults(self):
        for stop in ('No thank you','Do not call me','Stop calling'):
            self.start()
            result=await self.engine.handle_turn(self.ctx,stop)
            self.assertEqual(result.signal,'[DROP]')
            self.assertFalse(self.ctx.permission_to_continue)
            self.assertNotIn('Thanks for confirming',result.response_text)
        self.assertIn('an automated assistant',CampaignConfig().format_greeting())

if __name__=='__main__':unittest.main()
