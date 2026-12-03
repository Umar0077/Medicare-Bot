"""Handoff exception evidence; no native Asterisk or acoustic acceptance claim."""
import asyncio
import unittest
from unittest.mock import AsyncMock
from scripts.synthetic_sip_acceptance import retain_call_evidence,wait_for_private_closer
from scripts.review_sip_handoff import safe_case


class HandoffEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_exception_cleanup_preserves_owned_final_report_and_failure(self):
        report={'conversation_outcome':'TRANSFER_READY','terminal_response':[{'phase':'completed'}],
                'route_attempts':[{'permitted':False,'reasons':['handoff_not_pending']}]}
        rpc=AsyncMock(return_value={'finished':True,'report':report})
        case={'status':'FAIL','failure':'closer_ringing_deadline_expired'}
        await retain_call_evidence(case,rpc,'a'*64)
        rpc.assert_awaited_once_with({'op':'guard_status','ticket':'a'*64})
        self.assertEqual(case['call'],report)
        self.assertEqual(case['status'],'FAIL')
        self.assertEqual(case['failure'],'closer_ringing_deadline_expired')

    async def test_missing_owned_report_never_substitutes_another_session(self):
        rpc=AsyncMock(side_effect=ValueError('guard_call_not_owned'))
        case={};await retain_call_evidence(case,rpc,'a'*64)
        self.assertNotIn('call',case)
        self.assertEqual(case['call_evidence'],'unavailable_for_owned_ticket')
        self.assertEqual(rpc.await_count,1)

    async def test_still_active_session_is_not_claimed_terminal(self):
        case={};await retain_call_evidence(case,AsyncMock(return_value={'finished':False,'conversation_outcome':None}),'a'*64)
        self.assertEqual(case['call_evidence'],'not_terminal')
        self.assertNotIn('call',case)

    async def test_closer_wait_distinguishes_engine_route_and_caller_end(self):
        for report,reason in [({'conversation_outcome':None},'engine_transfer_not_ready'),
            ({'conversation_outcome':'TRANSFER_READY','route_attempts':[{'permitted':False}]},'private_return_route_denied'),
            ({'conversation_outcome':'TRANSFER_READY','return_issued':True},'caller_ended_before_closer_ringing')]:
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,reason):
                await wait_for_private_closer(asyncio.Event(),AsyncMock(return_value={'finished':True,'report':report}))

    async def test_ringing_requires_endpoint_event_not_monitor_consent(self):
        ringing=asyncio.Event();calls=0
        async def poll():
            nonlocal calls
            calls+=1
            if calls==2:ringing.set()
            return {'finished':False,'return_issued':True,'conversation_outcome':'TRANSFER_READY'}
        await wait_for_private_closer(ringing,poll)
        self.assertEqual(calls,2)

    def test_export_omits_admission_and_channel_identifiers(self):
        result=safe_case({'scenario':'handoff','call':{'guard_id':'SECRET','caller_alias':'SECRET',
            'bot_text':['Fictional text'],'conversation_outcome':None},'last_call_status':{'ticket':'SECRET','report':{'guard_id':'SECRET'}}})
        self.assertNotIn('SECRET',str(result))
        self.assertTrue(result['call_report_present'])

    def test_media_detach_classification_survives_safe_review(self):
        trace=[{'stage':'peer_eof','classification':'planned_handoff_detach',
                'handoff_before':'pending','handoff_after':'pending','elapsed_seconds':1.2}]
        result=safe_case({'call':{'media_detach':trace},'last_call_status':{'media_detach':trace}})
        self.assertEqual(result['call']['media_detach'],trace)
        self.assertEqual(result['last_call_status']['media_detach'],trace)
