"""Fail-closed configuration: this build cannot enable external telephony."""
from dataclasses import dataclass
from typing import Mapping
import os
import math


@dataclass(frozen=True)
class SimulationConfig:
    mode: str = "simulation"
    external_enabled: bool = False
    ami_enabled: bool = False
    vicidial_enabled: bool = False
    live_control: bool = False
    sample_rate: int = 8000
    media_profile: str = 'asterisk18'
    internal_rate: int = 16000
    frame_ms: int = 20
    max_sessions: int = 10
    max_pending: int = 10
    provider_budget: int = 10
    max_frame_bytes: int = 4096
    max_buffer_ms: int = 2000
    global_queue_frames: int = 1000
    initialization_timeout: float = 5.0
    idle_timeout: float = 30.0
    handoff_timeout: float = 5.0
    cleanup_timeout: float = 1.0
    max_events: int = 2048
    closer: str = "SIM_CLOSER"
    closer_agent: str = "SIM_CLOSER_AGENT"

    def __post_init__(self):
        integer_limits=(self.sample_rate,self.internal_rate,self.frame_ms,self.max_sessions,
                        self.max_pending,self.provider_budget,self.max_frame_bytes,self.max_buffer_ms,
                        self.global_queue_frames,self.max_events)
        if any(type(value) is not int or value<=0 for value in integer_limits):
            raise ValueError('Rates, frame sizes and resource limits must be positive integers')
        if self.mode != "simulation" or any((self.external_enabled,self.ami_enabled,self.vicidial_enabled,self.live_control)):
            raise ValueError("External telephony is not implemented or permitted in this build")
        if self.sample_rate not in (8000,16000) or self.internal_rate != 16000:
            raise ValueError("Only mono PCM16 8/16 kHz media and 16 kHz internal audio are supported")
        if self.media_profile not in {'asterisk18','generic_simulation'} or (self.media_profile=='asterisk18' and self.sample_rate!=8000):
            raise ValueError('Asterisk 18 target requires 8 kHz; alternate rates are generic simulation only')
        if self.frame_ms not in (10,20,40) or self.max_buffer_ms < self.frame_ms:
            raise ValueError("Invalid frame/buffer duration")
        if any(not math.isfinite(v) or v <= 0 for v in (self.max_sessions,self.max_pending,self.provider_budget,
                self.max_frame_bytes,self.global_queue_frames,self.initialization_timeout,
                self.idle_timeout,self.handoff_timeout,self.cleanup_timeout,self.max_events)):
            raise ValueError("Limits and deadlines must be positive")
        if self.max_frame_bytes > 65535 or self.closer != "SIM_CLOSER" or self.closer_agent != "SIM_CLOSER_AGENT":
            raise ValueError("Only the fictional SIM_CLOSER route is available")

    @classmethod
    def from_env(cls, env: Mapping[str,str] | None = None):
        env = os.environ if env is None else env
        boolean={"external_enabled":"TELEPHONY_ENABLED","ami_enabled":"AMI_ENABLED",
                 "vicidial_enabled":"VICIDIAL_ENABLED","live_control":"TELEPHONY_ALLOW_LIVE_CONTROL"}
        values={}
        for field,key in boolean.items():
            raw=env.get(key,"false").lower()
            if raw not in ("true","false"): raise ValueError(f"Invalid boolean: {key}")
            values[field]=raw=="true"
        values['mode']=env.get('TELEPHONY_MODE','simulation')
        values['media_profile']=env.get('TELEPHONY_MEDIA_PROFILE','asterisk18')
        for field in ('max_sessions','max_pending','provider_budget','max_frame_bytes','max_buffer_ms',
                      'global_queue_frames','sample_rate','frame_ms','max_events'):
            key='TELEPHONY_'+field.upper()
            if key in env: values[field]=int(env[key])
        for field in ('initialization_timeout','idle_timeout','handoff_timeout','cleanup_timeout'):
            key='TELEPHONY_'+field.upper()
            if key in env: values[field]=float(env[key])
        return cls(**values)
