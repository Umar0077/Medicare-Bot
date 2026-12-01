"""Non-biometric level diagnostics and optional local-only guided calibration."""
from collections import deque
import numpy as np


class MicrophoneQuality:
    def __init__(self):
        self.speech_levels=deque(maxlen=300)
        self.probabilities=deque(maxlen=300)
        self.peak=0.0
        self.samples=self.clipped=0
        self.status='not_calibrated'
        self.phase_frames=0
        self.noise_levels=[]
        self.calibration_speech=[]
        self.reference_speech=None
        self.calibration_noise=None
        self.settling_frames=0

    @property
    def active(self):return self.status in {'silence','speak','settling'}

    def start(self):
        self.status='silence';self.phase_frames=0
        self.noise_levels=[];self.calibration_speech=[]
        self.reference_speech=None;self.calibration_noise=None
        self.speech_levels.clear();self.probabilities.clear()
        self.samples=self.clipped=0;self.peak=0.0
        self.settling_frames=0

    def observe(self,frame,p,rms,confirmed_noise):
        self.samples+=len(frame)
        self.clipped+=int(np.count_nonzero(np.abs(frame)>=.999))
        self.probabilities.append(float(p))
        if p>=.7:
            self.speech_levels.append(float(rms))
            self.peak=max(self.peak,float(np.max(np.abs(frame)))*32768)
        if not self.active:return
        if self.status=='settling':
            self.settling_frames+=1
            self.phase_frames=self.phase_frames+1 if confirmed_noise else 0
            if self.phase_frames>=13:self.status='complete'
            elif self.settling_frames>=625:self.status='retry_silence'
            return
        self.phase_frames+=1
        if self.status=='silence':
            if confirmed_noise:self.noise_levels.append(float(rms))
            if self.phase_frames*32>=3000:
                if len(self.noise_levels)<32:
                    self.status='retry_silence';return
                self.calibration_noise=float(np.median(self.noise_levels))
                self.status='speak';self.phase_frames=0
        else:
            if p>=.7:self.calibration_speech.append(float(rms))
            if self.phase_frames*32>=6000:
                if len(self.calibration_speech)<4:
                    self.status='retry_speech';return
                self.reference_speech=float(np.median(self.calibration_speech))
                self.status='settling';self.phase_frames=0

    def snapshot(self,noise,rms):
        snr=20*np.log10(max(rms,1)/max(noise,1)) if noise>0 else None
        # Energy-to-noise ratio is an acoustic estimate, not true source SNR.
        return {'calibration_status':self.status,'calibration_phase_ms':self.phase_frames*32,
                'normal_speech_rms':round(float(np.median(self.speech_levels)),1) if self.speech_levels else None,
                'peak_speech_level':round(self.peak,1),'estimated_snr_db':round(float(snr),1) if snr is not None else None,
                'clipped_sample_percent':round(100*self.clipped/max(1,self.samples),4),
                'vad_probability_p10_p50_p90':[round(float(v),3) for v in np.quantile(self.probabilities,[.1,.5,.9])] if self.probabilities else [],
                'calibrated_speech_rms':self.reference_speech,'calibrated_noise_rms':self.calibration_noise}
