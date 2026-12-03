"""Deterministic speech-policy and recorded-ASR assertion tests; not native SIP proof."""
import unittest
from voicebot.config import CampaignConfig
from voicebot.models import SessionContext, ConversationState, CustomerIntent
from voicebot.state_machine import ConversationEngine
from voicebot.nlu import is_explicit_agent_consent
from scripts.synthetic_sip_acceptance import PHRASES, semantic_checks


class GreetingSemanticTests(unittest.IsolatedAsyncioTestCase):
    def session(self, user_first=True):
        engine=ConversationEngine()
        ctx=SessionContext(client_id='SIM_SEMANTICS')
        engine.start_session(ctx,CampaignConfig(),user_first=user_first)
        return engine,ctx

    async def test_exact_harness_question_discloses_identity_and_answers_purpose(self):
        engine,ctx=self.session()
        turn=await engine.handle_turn(ctx,PHRASES['greeting'])
        self.assertEqual(turn.detected_intent,CustomerIntent.PURPOSE_QUESTION)
        self.assertIn('automated assistant',turn.response_text)
        self.assertIn(ctx.campaign_snapshot.company_name,turn.response_text)
        self.assertIn(ctx.campaign_snapshot.bot_name,turn.response_text)
        self.assertTrue(all(semantic_checks('greeting',turn.response_text,{}).values()))
        self.assertNotIn('How are you doing today',turn.response_text)
        self.assertTrue(ctx.introduction_delivered)
        self.assertFalse(ctx.transfer_consent)
        self.assertIsNone(turn.signal)
        repeat=await engine.handle_turn(ctx,PHRASES['greeting'])
        self.assertNotIn(ctx.campaign_snapshot.company_name,repeat.response_text)
        self.assertNotEqual(repeat.response_text,turn.response_text)

    async def test_first_purpose_variants_preserve_disclosure(self):
        for utterance in ('Are you selling anything?', 'Is this a scam?', 'What is this about?'):
            with self.subTest(utterance=utterance):
                engine,ctx=self.session()
                turn=await engine.handle_turn(ctx,utterance)
                self.assertIn('automated assistant',turn.response_text)
                self.assertIn(ctx.campaign_snapshot.company_name,turn.response_text)
                self.assertFalse(ctx.transfer_consent)
                self.assertIsNone(turn.signal)

    async def test_bot_first_purpose_does_not_repeat_introduction(self):
        engine,ctx=self.session(False)
        turn=await engine.handle_turn(ctx,PHRASES['greeting'])
        self.assertNotIn(ctx.campaign_snapshot.company_name,turn.response_text)
        self.assertNotIn('automated assistant',turn.response_text)

    async def test_stop_precedence_before_and_after_purpose(self):
        for prior in (False,True):
            for phrase,outcome in [('refusal','NOT_INTERESTED'),('optout','DO_NOT_CALL'),('withdraw_ringing','DO_NOT_CALL')]:
                with self.subTest(prior=prior,phrase=phrase):
                    engine,ctx=self.session()
                    if prior: await engine.handle_turn(ctx,PHRASES['greeting'])
                    turn=await engine.handle_turn(ctx,PHRASES[phrase]+' Why are you calling?')
                    self.assertEqual(turn.signal,'[DROP]')
                    self.assertEqual(turn.final_outcome.value,outcome)
                    self.assertFalse(ctx.transfer_consent)
                    self.assertNotIn('automated assistant',turn.response_text)

    async def test_harness_consent_requires_completed_screening(self):
        engine,ctx=self.session(False)
        for phrase in ('well','permission','coverage','age'):
            turn=await engine.handle_turn(ctx,PHRASES[phrase])
            self.assertIsNone(turn.signal)
            self.assertFalse(ctx.transfer_consent)
        self.assertEqual(ctx.state,ConversationState.TRANSFER_CONSENT)
        ambiguous=await engine.handle_turn(ctx,'Maybe, I am not sure.')
        self.assertNotEqual(ambiguous.signal,'[TRANSFER]')
        self.assertFalse(ctx.transfer_consent)
        consent=await engine.handle_turn(ctx,PHRASES['consent'])
        self.assertEqual(consent.signal,'[TRANSFER]')
        self.assertTrue(ctx.transfer_consent)

    async def test_agent_answer_cannot_skip_screening_or_override_stop(self):
        for utterance in (PHRASES['consent'], PHRASES['consent']+' Do not call me again.',
                          PHRASES['consent']+' I withdraw my consent.'):
            engine,ctx=self.session()
            turn=await engine.handle_turn(ctx,utterance)
            self.assertNotEqual(turn.signal,'[TRANSFER]')
            self.assertFalse(ctx.transfer_consent)
        engine,ctx=self.session()
        ctx.state=ConversationState.TRANSFER_CONSENT
        turn=await engine.handle_turn(ctx,PHRASES['consent'])
        self.assertNotEqual(turn.signal,'[TRANSFER]')
        self.assertFalse(ctx.transfer_consent)

    async def test_qualified_consent_gate_rejects_uncertainty_and_stops(self):
        for answer in ('Maybe I would like to speak with a representative.',
                       'Yes, I would like to speak with a representative, but not now.',
                       'Yes, I would like to speak with a representative?',
                       'Can I speak with a representative?',
                       PHRASES['consent']+' Do not call me again.',
                       PHRASES['consent']+' I withdraw my consent.'):
            with self.subTest(answer=answer):
                engine,ctx=self.session(False)
                for phrase in ('well','permission','coverage','age'):
                    await engine.handle_turn(ctx,PHRASES[phrase])
                self.assertFalse(is_explicit_agent_consent(answer))
                turn=await engine.handle_turn(ctx,answer)
                self.assertNotEqual(turn.signal,'[TRANSFER]')
                self.assertFalse(ctx.transfer_consent)


class RecordedAssertionTests(unittest.TestCase):
    def test_old_reply_exposes_call_and_disclosure_failures(self):
        checks=semantic_checks('greeting',"I'm here to ask a couple of Medicare-related questions, if that's okay with you.",{})
        self.assertEqual([name for name,passed in checks.items() if not passed],['call_purpose_heard','automated_identity_heard'])

    def test_engine_text_never_replaces_missing_recorded_disclosure(self):
        checks=semantic_checks('greeting','Medicare call',{'bot_text':["I'm Lisa, an automated assistant."]})
        self.assertFalse(checks['automated_identity_heard'])
        self.assertFalse(any(semantic_checks('greeting','',{}).values()))

    def test_refusal_and_optout_outcome_and_continuation_checks(self):
        for scenario,outcome in [('refusal','NOT_INTERESTED'),('optout','DO_NOT_CALL')]:
            call={'conversation_outcome':outcome}
            self.assertTrue(all(semantic_checks(scenario,'Understood. Goodbye.',call).values()))
            self.assertFalse(all(semantic_checks(scenario,'Understood. Two quick questions.',call).values()))
            self.assertFalse(all(semantic_checks(scenario,'Goodbye.',{},closer_connected=True).values()))

    def test_handoff_needs_both_recorded_phrases_and_verified_transfer(self):
        call={'handoff':'verified','conversation_outcome':'TRANSFER_READY'}
        args=dict(closer_transcript='Copper nine.')
        self.assertTrue(all(semantic_checks('handoff','Violet seven.',call,**args).values()))
        for wrong in ({'handoff':'acknowledged','conversation_outcome':'TRANSFER_READY'}, {'handoff':'verified'}):
            self.assertFalse(all(semantic_checks('handoff','Violet seven.',wrong,**args).values()))
        self.assertFalse(all(semantic_checks('handoff','',call,**args).values()))

    def test_withdrawal_needs_stop_no_answer_and_suppression(self):
        call={'guard_stopped':True,'suppression_persisted':True}
        self.assertTrue(all(semantic_checks('withdraw_ringing','',call).values()))
        self.assertFalse(all(semantic_checks('withdraw_ringing','',call,closer_connected=True).values()))
        self.assertFalse(all(semantic_checks('withdraw_ringing','',{}).values()))
