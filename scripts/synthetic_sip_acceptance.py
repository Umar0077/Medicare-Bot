"""Real private SIP/PCMU/ASR acceptance; needs no sipp or installed softphone."""
import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import sys
import time
import urllib.request
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telephony.synthetic_sip import SyntheticEndpoint
from telephony.caller_guard import CallerGuard
from telephony.audio import SpeechDecoder,EncodedSpeech,PCMResampler
from scripts.sip_lab_agi import rpc
from scripts.check_sip_lab import check
from telephony.sip_diagnostics import private_peer_evidence

PHRASES={
 'greeting':'Hello Lisa. Can you tell me why you are calling?',
 'refusal':'No thank you. I am not interested.',
 'optout':'Please do not call me again. Remove me from your calling list.',
 'withdraw_ringing':'Stop. I withdraw my consent. Do not call me again.',
 'well':"I'm doing well.", 'permission':'Yes.', 'coverage':'Both Part A and Part B.',
 'age':'I am seventy four years old.', 'consent':'Yes, I would like to speak with a representative.',
 'caller_check':'The caller verification phrase is copper nine.',
 'closer_check':'The closer verification phrase is violet seven.'}


async def speech(text):
    import edge_tts
    data=bytearray()
    async with asyncio.timeout(30):
        async for chunk in edge_tts.Communicate(text,'en-US-GuyNeural').stream():
            if chunk['type']=='audio': data.extend(chunk['data'])
            if len(data)>512000: raise ValueError('fixture_audio_bound')
    decoder=SpeechDecoder();resampler=PCMResampler(16000,8000)
    try:
        pcm=decoder.decode(EncodedSpeech(bytes(data),'audio/mpeg','edge_tts','en-US-GuyNeural'))
        return b''.join(resampler.process(pcm[i:i+2048]) for i in range(0,len(pcm),2048))
    finally:
        await decoder.close();await resampler.close()


def transcribe(path,key):
    data=path.read_bytes()
    request=urllib.request.Request('https://api.deepgram.com/v1/listen?model=nova-3&language=en&punctuate=true&utterances=true',
        data=data,headers={'Authorization':'Token '+key,'Content-Type':'audio/wav'},method='POST')
    with urllib.request.urlopen(request,timeout=45) as response: result=json.load(response)
    alt=result['results']['channels'][0]['alternatives'][0]
    return {'transcript':alt['transcript'],'words':alt.get('words',[]),'confidence':alt['confidence'],
            'method':'real Nova-3 prerecorded ASR; not human listening'}


def semantic_checks(scenario, caller_transcript, call, *, closer_transcript='', closer_connected=False):
    """Named assertions on recorded ASR, never a substitute engine transcript."""
    text=re.sub('[^a-z0-9 ]','',caller_transcript.lower())
    if scenario=='greeting':
        return {'medicare_topic_heard':'medicare' in text,
                'call_purpose_heard':'call' in text,
                'automated_identity_heard':'automated assistant' in text}
    if scenario=='handoff':
        return {'closer_phrase_heard_by_caller':'violet seven' in text,
                'caller_phrase_heard_by_closer':'copper nine' in closer_transcript.lower(),
                'private_bridge_verified':call.get('handoff')=='verified',
                'explicit_transfer_outcome':call.get('conversation_outcome')=='TRANSFER_READY'}
    if scenario=='withdraw_ringing':
        return {'retained_media_stop_observed':bool(call.get('guard_stopped')),
                'closer_not_connected':not closer_connected,
                'fictional_suppression_persisted':bool(call.get('suppression_persisted'))}
    if scenario not in {'refusal','optout'}:
        raise ValueError('unknown_semantic_scenario')
    return {'termination_acknowledgment_heard':any(word in text for word in ('understood','goodbye','thank')),
            'no_unverified_dnc_claim':'adding your number' not in text,
            'no_continued_screening':'two quick' not in text and 'would that be okay' not in text,
            'expected_stop_outcome':call.get('conversation_outcome')==('DO_NOT_CALL' if scenario=='optout' else 'NOT_INTERESTED'),
            'closer_not_connected':not closer_connected}


async def execute(args):
    output=Path(args.output);output.mkdir(mode=0o700,parents=True,exist_ok=False)
    report={'status':'FAIL','scope':'private_loopback_SIP_only','vicidial_side_verified':False,'cases':[],'stage':'private_startup'}
    async def control(request):return await asyncio.to_thread(rpc,request,args.control)
    try:
        report['stage']='credential_read'
        key=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'deepgram').read_text().strip()
        if not key: raise ValueError('empty_provider_credential')
        report['stage']='private_startup'
        report['startup']=await check(Path(args.root))
        async with asyncio.timeout(15):
            while True:
                try:health=await control({'op':'health'})
                except (FileNotFoundError,ConnectionRefusedError):
                    await asyncio.sleep(.1);continue
                if health.get('calls') or health.get('reconciliation_required') or health.get('pending_enrollments') or health.get('port')!=9025:
                    raise ValueError('private_gateway_not_idle_and_ready')
                if health.get('ami_ready'):break
                await asyncio.sleep(.1)
        report['private_peer_evidence']=await private_peer_evidence(args.root)
        report['stage']='synthetic_speech_preparation'
        audio={name:await speech(text) for name,text in PHRASES.items()}
        secret=(Path(args.root)/'sip.secret').read_text().strip()
        for scenario in args.scenarios:
            folder=output/scenario;folder.mkdir(mode=0o700)
            case={'scenario':scenario,'status':'FAIL','stage':'enroll'};report['cases'].append(case)
            caller=SyntheticEndpoint('caller',secret)
            closer=SyntheticEndpoint('closer',secret,answer_delay=12 if scenario=='withdraw_ringing' else .2)
            guard=None;ticket=None
            try:
                errors_before=(await control({'op':'health'}))['errors']
                # Bind both endpoints before admission, so a missing port cannot consume a ticket.
                await caller.start();await closer.start()
                participant='SIM_TEST_'+uuid4().hex
                ticket=(await control({'op':'enroll','participant':participant,'agent':'SIM_RA_A',
                    'mode':'user_first' if scenario=='greeting' else 'bot_first'}))['ticket']
                guard=CallerGuard(caller,key,ticket,control)
                await guard.start()
                case['stage']='authenticated_sip_invite'
                await caller.invite_call(ticket)
                async def status():return await control({'op':'guard_status','ticket':ticket})
                async def wait(predicate,seconds=25):
                    async with asyncio.timeout(seconds):
                        while True:
                            await control({'op':'health'})  # Reap independently completed calls.
                            current=await status()
                            if guard.failure: raise ValueError(guard.failure)
                            if predicate(current):return current
                            if current.get('finished'):raise ValueError('call_finished_before_expected_condition')
                            await asyncio.sleep(.1)
                await wait(lambda s:s.get('ready'))
                if scenario!='greeting':await wait(lambda s:s.get('completed',0)>=1 and s.get('listening'))
                script=['well','permission','coverage','age','consent'] if scenario in {'handoff','withdraw_ringing'} else [scenario]
                for phrase in script:
                    case['stage']='spoken_'+phrase
                    before=(await status()).get('completed',0)
                    caller.mark('speech_'+phrase)
                    await caller.say(audio[phrase])
                    await wait(lambda s:s.get('finished') or s.get('return_issued') or
                        (s.get('completed',0)>before and s.get('listening')))
                if scenario in {'handoff','withdraw_ringing'}:
                    case['stage']='closer_ringing'
                    await asyncio.wait_for(closer.ringing.wait(),10)
                    if scenario=='withdraw_ringing':
                        # Only speech travels to the guard; no scripted transcript injection.
                        await caller.say(audio['withdraw_ringing'])
                        await asyncio.wait_for(caller.ended.wait(),8)
                        await asyncio.wait_for(closer.ended.wait(),5)
                        if closer.connected.is_set():raise ValueError('closer_answered_after_withdrawal')
                    else:
                        await asyncio.wait_for(closer.connected.wait(),10)
                        await wait(lambda s:s.get('handoff')=='verified')
                        case['stage']='bidirectional_closer_phrase_exchange'
                        await closer.say(audio['closer_check']); await asyncio.sleep(.5)
                        await caller.say(audio['caller_check']); await asyncio.sleep(.5)
                        await caller.hangup()
                elif scenario=='greeting':
                    await caller.hangup()
                else:
                    await asyncio.wait_for(caller.ended.wait(),10)
                case['stage']='cleanup'
                final=await wait(lambda s:s.get('finished'),10)
                case['call']=final['report']
                if scenario in {'refusal','optout','withdraw_ringing'} and closer.connected.is_set():
                    raise ValueError('unexpected_closer_connection')
                if scenario=='handoff' and not closer.acked:
                    raise ValueError('closer_ack_missing')
                if scenario=='withdraw_ringing' and not case['call'].get('guard_stopped'):
                    raise ValueError('no_retained_media_withdrawal_evidence')
                health=await control({'op':'health'})
                if health['calls'] or health['admissions'] or health['active_sessions'] or any(health['capacity'].values()) or health['reconciliation_required']:
                    raise ValueError('private_resources_not_released')
                if health['errors']!=errors_before:raise ValueError('gateway_reported_session_error')
                if scenario in {'optout','withdraw_ringing'}:
                    if not case['call'].get('suppression_persisted'):
                        raise ValueError('durable_suppression_not_verified')
                    try:
                        await control({'op':'enroll','participant':participant,'agent':'SIM_RA_A','mode':'user_first'})
                    except ValueError: case['suppression_reentry']='REJECTED'
                    else: raise ValueError('suppression_reentry_allowed')
                case['status']='PRIVATE_PROTOCOL_PASS_SEMANTICS_PENDING'
            except Exception as exc:
                case['error_type']=type(exc).__name__
                case['failure']=str(exc) if isinstance(exc,ValueError) and re.fullmatch('[a-z0-9_]+',str(exc)) else 'bounded_operation_failed'
            finally:
                cleanup=await asyncio.gather(caller.close(),closer.close(),
                    *( [guard.close()] if guard else [] ),return_exceptions=True)
                if any(isinstance(result,BaseException) for result in cleanup):
                    case['status']='FAIL_CLEANUP'
                    case['cleanup_errors']=[type(result).__name__ for result in cleanup if isinstance(result,BaseException)]
                if caller.failure or closer.failure or (guard and guard.failure):
                    case['status']='FAIL_ENDPOINT_OR_GUARD'
                    case['endpoint_failures']=[x for x in (caller.failure,closer.failure,guard.failure if guard else None) if x]
                if ticket:
                    try:await control({'op':'revoke_unused','ticket':ticket})
                    except Exception:case['status']='FAIL_ADMISSION_CLEANUP'
                caller.save(folder/'caller');closer.save(folder/'closer')
                case.update(caller_packets=caller.rx_packets,closer_packets=closer.rx_packets,
                            caller_timeline=caller.timeline,closer_timeline=closer.timeline,
                            caller_sip_evidence=caller.sip_evidence,caller_rejection=caller.rejection,
                            retained_guard_finals=guard.events if guard else [])
                try:
                    async with asyncio.timeout(10):
                        while True:
                            final_health=await control({'op':'health'})
                            case['final_cleanup']={k:final_health[k] for k in ('calls','admissions','active_sessions','capacity','pending_enrollments','reconciliation_required','errors')}
                            if not final_health['calls'] and not final_health['admissions'] and not final_health['active_sessions'] and not any(final_health['capacity'].values()) and not final_health['pending_enrollments']:break
                            await asyncio.sleep(.1)
                    if final_health['reconciliation_required']:raise ValueError('cleanup_hold')
                except Exception:case['status']='FAIL_FINAL_RESOURCE_CLEANUP'
            if case['status'].startswith('PRIVATE_PROTOCOL_PASS'):
                # Persist protocol evidence before any remote transcription can fail.
                (folder/'report.json').write_text(json.dumps(case,indent=2)+'\n')
                case['stage']='recording_semantic_verification'
                caller_asr=await asyncio.to_thread(transcribe,folder/'caller-received.wav',key)
                case['caller_received_asr']=caller_asr
                case['caller_sent_asr']=await asyncio.to_thread(transcribe,folder/'caller-sent.wav',key)
                closer_asr={'transcript':''}
                if scenario=='handoff':
                    closer_asr=await asyncio.to_thread(transcribe,folder/'closer-received.wav',key)
                    case['closer_received_asr']=closer_asr
                case['semantic_checks']=semantic_checks(scenario,caller_asr['transcript'],case['call'],
                    closer_transcript=closer_asr['transcript'],closer_connected=closer.connected.is_set())
                case['failed_semantic_checks']=[name for name,passed in case['semantic_checks'].items() if not passed]
                case['status']='PASS_PRIVATE_LAB_ASR_CRITERIA' if not case['failed_semantic_checks'] else 'FAIL_SEMANTIC_CRITERIA'
            (folder/'report.json').write_text(json.dumps(case,indent=2)+'\n')
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
            if not case['status'].startswith('PASS_'):break
        report['status']='PASS_PRIVATE_LAB_ONLY' if len(report['cases'])==len(args.scenarios) and all(c['status'].startswith('PASS_') for c in report['cases']) else 'FAIL'
    except Exception as exc:
        report['error_type']=type(exc).__name__
        report['failure']=str(exc) if isinstance(exc,ValueError) and re.fullmatch('[a-z0-9_]+',str(exc)) else 'bounded_operation_failed'
    finally:
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['status'])
    return 0 if report['status']=='PASS_PRIVATE_LAB_ONLY' else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    p.add_argument('--control',default='/run/lisa-sip-lab/control.sock')
    p.add_argument('--authorized-synthetic',action='store_true',required=True)
    p.add_argument('--scenarios',nargs='+',choices=['greeting','refusal','optout','handoff','withdraw_ringing'],
                   default=['greeting','refusal','optout','handoff','withdraw_ringing'])
    args=p.parse_args();os.umask(0o077);logging.disable(logging.CRITICAL)
    return asyncio.run(execute(args))


if __name__=='__main__':raise SystemExit(main())
