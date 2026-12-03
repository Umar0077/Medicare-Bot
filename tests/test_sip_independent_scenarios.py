import copy
import unittest
from scripts.synthetic_sip_acceptance import continuation_blockers, semantic_checks


class IndependentScenarioTests(unittest.TestCase):
    def fixture(self,scenario='refusal'):
        call={'caller_terminal_observed':True,'media_closed':True,'observation_gap':False,
              'suppression_write_failed':False,'conversation_outcome':'NOT_INTERESTED'}
        health={'calls':0,'admissions':0,'active_sessions':0,'pending_enrollments':0,
                'capacity':dict(active=0,pending=0,providers=0,queued=0),
                'errors':0,'reconciliation_required':False,'ami_ready':True,'ready':True}
        case={'scenario':scenario,'status':'FAIL_SEMANTIC_CRITERIA','call':call,
              'final_cleanup':copy.deepcopy(health),'semantic_checks':semantic_checks(scenario,'',call)}
        return case,health

    def test_missing_ack_allows_next_independent_case_but_keeps_failure(self):
        case,health=self.fixture()
        self.assertEqual(continuation_blockers(case,health,0),[])
        self.assertEqual(case['status'],'FAIL_SEMANTIC_CRITERIA')
        self.assertFalse(case['semantic_checks']['termination_acknowledgment_heard'])

    def test_optout_missing_ack_requires_valid_outcome_and_cleanup(self):
        case,health=self.fixture('optout')
        case['call']['conversation_outcome']='DO_NOT_CALL'
        case['semantic_checks']=semantic_checks('optout','',case['call'])
        self.assertEqual(continuation_blockers(case,health,0),[])
        case['call']['suppression_write_failed']=True
        self.assertTrue(continuation_blockers(case,health,0))

    def test_safety_assertions_stop_even_after_clean_disconnect(self):
        case,health=self.fixture()
        for field in ('expected_stop_outcome','no_continued_screening','no_unverified_dnc_claim','closer_not_connected'):
            candidate=copy.deepcopy(case);candidate['semantic_checks'][field]=False
            self.assertIn('semantic_safety_failure_or_unknown',continuation_blockers(candidate,health,0))

    def test_every_unsafe_or_unknown_resource_blocks(self):
        case,health=self.fixture()
        changes={'calls':1,'admissions':1,'active_sessions':1,'pending_enrollments':1,
                 'errors':1,'reconciliation_required':True,'ami_ready':False,'ready':False,
                 'capacity':dict(active=0,pending=0,providers=1,queued=0)}
        for key,value in changes.items():
            with self.subTest(key=key):
                changed=copy.deepcopy(health);changed[key]=value
                self.assertTrue(continuation_blockers(case,changed,0))
                del changed[key]
                self.assertTrue(continuation_blockers(case,changed,0))

    def test_saved_cleanup_cannot_be_overridden_by_later_empty_health(self):
        case,health=self.fixture();case['final_cleanup']['calls']=1
        self.assertTrue(continuation_blockers(case,health,0))

    def test_protocol_errors_and_uncertain_ownership_stop(self):
        case,health=self.fixture()
        for status in ('FAIL_CLEANUP','FAIL_ENDPOINT_OR_GUARD','FAIL','FAIL_ADMISSION_CLEANUP'):
            candidate=copy.deepcopy(case);candidate['status']=status
            self.assertTrue(continuation_blockers(candidate,health,0))
        for field in ('caller_terminal_observed','media_closed'):
            candidate=copy.deepcopy(case);candidate['call'][field]=False
            self.assertTrue(continuation_blockers(candidate,health,0))
        for field in ('observation_gap','suppression_write_failed'):
            candidate=copy.deepcopy(case);candidate['call'][field]=True
            self.assertTrue(continuation_blockers(candidate,health,0))

    def test_missing_assertions_are_not_a_safe_semantic_failure(self):
        case,health=self.fixture();del case['semantic_checks']['closer_not_connected']
        self.assertTrue(continuation_blockers(case,health,0))

    def test_private_bridge_ack_is_not_enough_to_continue(self):
        case,health=self.fixture('handoff')
        case['call'].update(handoff='pending',conversation_outcome='TRANSFER_READY')
        case['semantic_checks']=semantic_checks('handoff','violet seven',case['call'],closer_transcript='copper nine')
        self.assertTrue(continuation_blockers(case,health,0))
        case['call']['handoff']='verified'
        case['semantic_checks']=semantic_checks('handoff','',case['call'],closer_transcript='')
        self.assertEqual(continuation_blockers(case,health,0),[])

class RunnerCollectionTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,unresolved=False,unsafe_last=False,handoff_failure=False):
        import asyncio,json,os,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch,AsyncMock
        from scripts import synthetic_sip_acceptance as runner
        state={'index':-1,'finished':False,'enrolled':False}
        scenarios=['handoff'] if handoff_failure else ['refusal','optout']
        _,health=IndependentScenarioTests().fixture();health['port']=9025
        def control(request,path=None):
            op=request['op']
            if op=='health':
                result=copy.deepcopy(health)
                if state.get('late_unsafe'):result['ami_ready']=False
                return result
            if op=='enroll':
                if state['enrolled']:raise ValueError('participant_suppressed')
                state['enrolled']=True;return {'ticket':'a'*64}
            if op=='revoke_unused':return {'revoked':False}
            if op=='guard_status':
                if not state['finished']:return {'ready':True,'completed':1+state.get('spoken',0),'listening':True,'finished':False}
                return {'finished':True,'report':{'media_closed':True,'caller_terminal_observed':not unresolved,
                    'handoff':'not_requested','observation_gap':False,'suppression_write_failed':False,
                    'conversation_outcome':None if handoff_failure else 'NOT_INTERESTED' if state['index']==0 else 'DO_NOT_CALL',
                    'suppression_persisted':state['index']==1}}
            raise AssertionError(op)
        class Endpoint:
            def __init__(self,role,*args,**kwargs):
                self.role=role;self.failure=None;self.rx_packets=10;self.timeline=[];self.sip_evidence=[];self.rejection=None
                self.connected=asyncio.Event();self.ended=asyncio.Event()
                self.ringing=asyncio.Event()
                if role=='caller':state.update(index=state['index']+1,finished=False,enrolled=False,spoken=0)
            async def start(self):pass
            async def invite_call(self,ticket):pass
            async def say(self,pcm):
                state['spoken']+=1
                state['finished']=not handoff_failure or state['spoken']==5
                if state['finished']:self.ended.set()
            async def close(self):pass
            def mark(self,label):pass
            def save(self,path):pass
        class Guard:
            failure=None;events=[]
            def __init__(self,*args):pass
            async def start(self):pass
            async def close(self):pass
        def asr(path,key):
            if unsafe_last and path.parent.name=='optout':state['late_unsafe']=True
            return {'transcript':'Lisa introduction' if path.parent.name=='refusal' and not unsafe_last else 'Understood. Goodbye.'}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'deepgram').write_text('fictional');(root/'sip.secret').write_text('a'*48)
            args=SimpleNamespace(output=str(root/'out'),root=str(root),control='fictional',scenarios=scenarios)
            with patch.dict(os.environ,{'CREDENTIALS_DIRECTORY':str(root)}), patch.object(runner,'SyntheticEndpoint',Endpoint), patch.object(runner,'CallerGuard',Guard), patch.object(runner,'rpc',control), patch.object(runner,'check',AsyncMock(return_value={})), patch.object(runner,'private_peer_evidence',AsyncMock(return_value={})), patch.object(runner,'speech',AsyncMock(return_value=b'fixture')), patch.object(runner,'transcribe',asr):
                code=await runner.execute(args)
            report=json.loads((root/'out/report.json').read_text())
        return code,report

    async def test_actual_runner_collects_optout_after_refusal_semantic_failure(self):
        code,report=await self.exercise()
        self.assertEqual(code,1)
        self.assertEqual(report['status'],'FAIL')
        self.assertEqual(report['failed_scenarios'],['refusal'])
        self.assertEqual(report['not_run'],[])
        self.assertEqual(report['cases'][1]['status'],'PASS_PRIVATE_LAB_ASR_CRITERIA')
        self.assertTrue(report['cases'][0]['continuation_allowed'])

    async def test_actual_runner_stops_when_call_ownership_is_unresolved(self):
        _,report=await self.exercise(unresolved=True)
        self.assertEqual(len(report['cases']),1)
        self.assertEqual(report['not_run'],['optout'])
        self.assertIn('call_ownership_unresolved',report['stop_conditions'])

    async def test_last_case_health_failure_cannot_be_reported_as_overall_pass(self):
        code,report=await self.exercise(unsafe_last=True)
        self.assertEqual(len(report['cases']),2)
        self.assertTrue(all(c['status'].startswith('PASS_') for c in report['cases']))
        self.assertEqual(code,1)
        self.assertEqual(report['status'],'FAIL')
        self.assertIn('gateway_or_observer_not_ready',report['stop_conditions'])

    async def test_failed_handoff_retains_final_call_report_without_semantic_pass(self):
        code,report=await self.exercise(handoff_failure=True)
        self.assertEqual(code,1)
        case=report['cases'][0]
        self.assertEqual(case['failure'],'engine_transfer_not_ready')
        self.assertEqual(case['call_evidence'],'retained_after_cleanup')
        self.assertIsNone(case['call']['conversation_outcome'])
        self.assertEqual(case['call']['handoff'],'not_requested')
        self.assertEqual(case['status'],'FAIL')
