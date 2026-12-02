"""Bounded, credential-free synthetic wait diagnostics; no network operations."""
import importlib.metadata
import platform
from pathlib import Path
from .monitoring import redact


class SimulationFailure(RuntimeError):
    def __init__(self,report):
        self.report=report
        super().__init__(f"Synthetic simulation failed at {report['wait_stage']}: {report['reason']}")


class SimulationTimeout(TimeoutError):
    def __init__(self,report):
        self.report=report
        super().__init__(f"Synthetic simulation timed out at {report['wait_stage']}; see diagnostic report")


def failure_report(transport,stage,reason,task=None):
    states=[e for e in transport.events if e.get('type')=='state']
    state=states[-1] if states else {}
    errors=[redact(e.get('message','')) for e in transport.events if e.get('type')=='error'][-5:]
    versions={}
    for name in ('numpy','onnxruntime','miniaudio','vosk'):
        try:versions[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:versions[name]='missing'
    return {
        'synthetic_only':True,'wait_stage':stage,'reason':reason,
        'runtime':{'python':platform.python_version(),'platform':platform.platform(),'packages':versions},
        'limits':{k:getattr(transport.config,k) for k in ('initialization_timeout','idle_timeout','cleanup_timeout','sample_rate','frame_ms')},
        'readiness':{'handshake':transport.handshake.is_set(),'opened':transport.opened,
                     'models_ready':transport.models_ready,'providers_ready':transport.providers_ready,
                     'microphone':dict(transport.microphone_initialization)},
        'core':{k:state.get(k) for k in ('session_epoch','introduction_started','generation_id','packets_rx','stt_conn_status','turn_phase')},
        'media':{'generation':transport.playout.generation,'ended_generation':transport.ended_generation,
                 'listening_generation':transport.listening_generation,
                 'speech_generations':sorted(transport.speech_generations),
                 'decoded_segments':transport.decoded_segments,'decoded_pcm_bytes':transport.decoded_pcm_bytes,
                 'decode_failures':transport.decode_failures,'generation_changes':transport.generation_changes,
                 'audio_end_events':transport.audio_end_events,'queued':transport.playout.queued,
                 'dispatched':transport.playout.dispatched,'completed':transport.playout.completed,
                 'pending':dict(transport.playout.pending),'playout_error':transport.playout.error,
                 'completion_enqueued':transport.completion_enqueued,'completion_received':transport.completion_received},
        'recent_errors':errors,
        'session_task':{'done':task.done() if task else None,
                        'stack':[{'file':Path(f.f_code.co_filename).name,'function':f.f_code.co_name,'line':f.f_lineno}
                                 for f in task.get_stack(limit=4)] if task and not task.done() else []},
    }
