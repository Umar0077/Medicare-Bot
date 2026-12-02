"""Local Silero VAD, optional conservative denoising, and per-session cloud speech gate.

Capture stays local during silence. This is speech detection, not speaker identification.
Silero v5.1: 16 kHz, 512 new samples plus 64 context samples, recurrent state (2,1,128).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import threading
import time

import numpy as np
from .microphone_quality import MicrophoneQuality

MODEL_PATH = Path(__file__).resolve().parent.parent / 'assets/silero/silero_vad_v5.1.onnx'
MODEL_SHA256 = '2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f'
_model = None
_model_lock = threading.Lock()


def load_model():
    global _model
    with _model_lock:
        if _model is None:
            import hashlib
            import onnxruntime as ort
            if hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest() != MODEL_SHA256:
                raise ValueError('Silero model checksum mismatch')
            options = ort.SessionOptions()
            options.intra_op_num_threads = options.inter_op_num_threads = 1
            _model = ort.InferenceSession(str(MODEL_PATH), sess_options=options, providers=['CPUExecutionProvider'])
    return _model


class SileroVAD:
    def __init__(self):
        self.model = load_model()
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros((1, 64), dtype=np.float32)

    def probability(self, frame):
        if frame.shape != (512,):
            raise ValueError('Silero requires exactly 512 mono samples at 16000 Hz')
        audio = np.concatenate((self.context, frame.reshape(1, -1)), axis=1).astype(np.float32)
        probability, self.state = self.model.run(None, {
            'input': audio, 'state': self.state, 'sr': np.array(16000, dtype=np.int64)})
        self.context = audio[:, -64:].copy()
        return float(probability[0, 0])


class GateState(str, Enum):
    WAITING_FOR_SPEECH = 'WAITING_FOR_SPEECH'
    SPEECH_CANDIDATE = 'SPEECH_CANDIDATE'
    SPEECH_ACTIVE = 'SPEECH_ACTIVE'
    TRAILING_SILENCE = 'TRAILING_SILENCE'
    FINALIZING = 'FINALIZING'
    GATE_CLOSED = 'GATE_CLOSED'


@dataclass
class MicSettings:
    threshold: float = .70
    end_threshold: float = .35
    minimum_speech_ms: int = 128
    pre_roll_ms: int = 300
    trailing_ms: int = 416
    denoise: bool = False
    neural: bool = True
    push_to_talk: bool = False
    close_talk: bool = False
    profile: str = 'legacy'
    enhancement: str = 'none'
    strength: str = 'balanced'
    pipeline: str = 'custom'
    foreground_filter: bool | None = None
    adaptive_filter: bool | None = None
    vad_gain_cap: float = 1.0
    output_gain_cap: float = 1.0
    continuous_pcm: bool = False


def pipeline_settings(mode='phase9', **options):
    """Stable modes cannot inherit experimental controls or calibration rejection."""
    if mode in {'phase9', 'browser'}:
        return MicSettings(pipeline=mode, push_to_talk=bool(options.get('push_to_talk', False)),
                           foreground_filter=False, adaptive_filter=False)
    if mode == 'quiet_speech':
        return MicSettings(pipeline=mode, pre_roll_ms=448, vad_gain_cap=8.0,
                           output_gain_cap=8.0, continuous_pcm=True,
                           push_to_talk=bool(options.get('push_to_talk', False)),
                           foreground_filter=False, adaptive_filter=False)
    if mode != 'experimental':
        raise ValueError('Unknown audio pipeline')
    options.setdefault('profile', 'office')
    return profile_settings(pipeline=mode, **options)


def bounded_gain(frame, cap):
    """Tested frame-local RMS normalization; never used to classify speech."""
    if cap <= 1:
        return frame, 1.0
    rms = float(np.sqrt(np.mean(frame * frame)))
    gain = max(1.0, min(cap, .02 / max(rms, 1e-8)))
    return frame * gain, gain


def profile_settings(profile='office', strength=None, enhancement='gtcrn', **overrides):
    presets = {
        'quiet': dict(threshold=.65, minimum_speech_ms=96, trailing_ms=384, strength='light'),
        'office': dict(threshold=.70, minimum_speech_ms=128, trailing_ms=416, strength='balanced'),
        'high_noise': dict(threshold=.75, minimum_speech_ms=160, trailing_ms=448, strength='strong'),
        'legacy': dict(threshold=.70, minimum_speech_ms=128, trailing_ms=416, strength='balanced'),
    }
    if profile not in presets:raise ValueError('Unknown microphone profile')
    if enhancement not in {'none','gtcrn'}:raise ValueError('Unknown enhancement backend')
    values=dict(presets[profile])
    if profile!='legacy':values['pre_roll_ms']=448 if profile=='high_noise' else 384
    values.update(overrides)
    if strength is not None:values['strength']=strength
    if values['strength'] not in {'light','balanced','strong'}:raise ValueError('Unknown suppression strength')
    return MicSettings(profile=profile,enhancement=enhancement,**values)


@dataclass
class GateAction:
    kind: str
    utterance_id: int
    epoch: int
    pcm: bytes = b''
    received_mono: float | None = None
    browser_end_ms: float | None = None


class AdaptiveDenoiser:
    """Optional mild spectral Wiener attenuation, 16 kHz / 512 samples.

    No native RNNoise binary is required. It is OFF by default to avoid stacking
    aggressive filtering on browser-native suppression. Update noise only on
    high-confidence non-speech; never normalize quiet speech upwards.
    """
    def __init__(self):
        self.noise = np.zeros(257, dtype=np.float32)
        self.gain = np.ones(257, dtype=np.float32)
        self.initialized = False

    def process(self, frame, non_speech):
        spectrum = np.fft.rfft(frame)
        power = np.abs(spectrum) ** 2
        if non_speech:
            if not self.initialized:
                self.noise = power.copy()
                self.initialized = True
            else:
                self.noise = .97 * self.noise + .03 * power
        target = np.sqrt(np.maximum(.16, 1 - self.noise / np.maximum(power, 1e-10)))
        self.gain = .6 * self.gain + .4 * target
        return np.fft.irfft(spectrum * self.gain, n=512).astype(np.float32)


class SmartMicrophone:
    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        if getattr(self, '_state', None) != value:
            self.state_since = time.monotonic()
        self._state = value

    def __init__(self, settings=None, vad=None):
        self.settings = settings or MicSettings()
        self.vad = vad or SileroVAD()
        self.epoch = 0
        self.utterance_id = 0
        self.bytes_received = self.bytes_sent = self.bytes_blocked = 0
        self.control_bytes = 0
        self.accepted_ms = self.rejected_ms = self.inference_ms = 0.0
        self.frames = 0
        self.context_refreshes = 0
        self.noise_floor = 0.0
        self.probability = self.raw_rms = self.processed_rms = 0.0
        self.last_voiced_mono = None
        self.onset_delay_ms = self.end_delay_ms = 0.0
        self.denoiser = AdaptiveDenoiser()
        self.enhancer = None
        self.enhancer_kind = 'none'
        self.enhancement_ms = 0.0
        self.quality = MicrophoneQuality()
        self.foreground_rejected_frames = 0
        self.last_speech_snr = 30.0
        self.last_rejection = 'none'
        self.recoveries = 0
        self.last_frame_at = time.monotonic()
        self.opened_at = None
        self.reset()

    def reset(self):
        self.epoch += 1
        self.vad.reset()
        self.state = GateState.WAITING_FOR_SPEECH
        self.buffer = np.empty(0, dtype=np.int16)
        self.pre_roll = deque(maxlen=max(1, int(np.ceil(self.settings.pre_roll_ms / 32))))
        self.candidate_frames = self.trailing_frames = 0
        self.idle_frames = 0
        self.open = False
        self.opened_at = None
        if self.enhancer is not None:self.enhancer.reset()

    def calibrate(self):
        # Only low-probability frames can update this estimate; no startup wait.
        self.noise_floor = 0.0
        self.denoiser = AdaptiveDenoiser()

    def start_calibration(self):
        self.reset()
        self.calibrate()
        self.quality.start()

    def clear_quality(self):
        self.quality=MicrophoneQuality()
        self.calibrate()

    def snapshot(self):
        return {**self.quality.snapshot(self.noise_floor,self.raw_rms),
                'pipeline':self.settings.pipeline,
                'state_age_ms':round((time.monotonic()-self.state_since)*1000),
                'last_rejection_reason':self.last_rejection,'gate_recoveries':self.recoveries,
                'activation_threshold':self.settings.threshold,'end_threshold':self.settings.end_threshold,
                'minimum_onset_ms':self.settings.minimum_speech_ms,
                'pre_roll_ms':self.settings.pre_roll_ms,
                'vad_gain_cap':self.settings.vad_gain_cap,
                'output_gain_cap':self.settings.output_gain_cap,
                'continuous_pcm':self.settings.continuous_pcm,
                'profile':self.settings.profile,'enhancement':self.enhancer_kind,'suppression_strength':self.settings.strength,
                'enhancement_compute_ms':round(self.enhancement_ms/max(1,self.frames),4),
                'enhancement_delay_ms':16 if self.enhancer_kind=='gtcrn' else 0,
                'foreground_rejected_frames':self.foreground_rejected_frames,
                'gate_state': self.state.value, 'gate_epoch': self.epoch,
                'utterance_id': self.utterance_id, 'speech_probability': round(self.probability, 4),
                'raw_rms': round(self.raw_rms, 1), 'processed_rms': round(self.processed_rms, 1),
                'noise_floor': round(self.noise_floor, 1), 'accepted_speech_ms': self.accepted_ms,
                'rejected_noise_ms': self.rejected_ms, 'audio_bytes_sent': self.bytes_sent,
                'audio_bytes_blocked': self.bytes_blocked, 'onset_detection_ms': self.onset_delay_ms,
                'control_silence_bytes': self.control_bytes,
                'last_voiced_mono': self.last_voiced_mono,
                'vad_context_refreshes': self.context_refreshes,
                'vad_end_delay_ms': self.end_delay_ms,
                'mean_vad_compute_ms': round(self.inference_ms / max(1, self.frames), 4)}

    def recover(self, now=None):
        """Wall-clock bounds also work when capture stops sending frames.

        Never synthesize speech. Finalize only an already accepted utterance;
        continuous speech is segmented after 60 seconds, not discarded.
        """
        now = time.monotonic() if now is None else now
        age = now-self.state_since
        stalled = now-self.last_frame_at >= 2
        expired = self.open and self.opened_at is not None and now-self.opened_at >= 60
        if (self.open and (stalled or expired or (self.state == GateState.TRAILING_SILENCE and age >= 2))
                or self.state in {GateState.SPEECH_CANDIDATE, GateState.FINALIZING} and age >= 2):
            was_open, uid, epoch = self.open, self.utterance_id, self.epoch
            self.reset()
            self.recoveries += 1
            self.last_rejection = 'capture_timeout' if stalled else 'state_timeout'
            if was_open:
                return [GateAction('end', uid, epoch, received_mono=self.last_voiced_mono or now)]
        return []

    def process(self, pcm, received_mono=None, browser_end_ms=None, *, blocked=False, ptt_pressed=False, playback=False):
        recovery = self.recover()
        if pcm:self.last_frame_at = time.monotonic()
        self.bytes_received += len(pcm)
        if not blocked and self.settings.push_to_talk and not ptt_pressed and self.open:
            # Button release is an explicit end, followed by silence rather than room audio.
            uid, epoch = self.utterance_id, self.epoch
            # Preserve the final partial frame captured while held. Never add
            # the release packet (which may contain a different speaker).
            tail = self.buffer.astype('<i2').tobytes()
            self.reset()
            self.state = GateState.FINALIZING
            silence = bytes(int(16000 * 2 * self.settings.trailing_ms / 1000))
            self.bytes_sent += len(silence)
            self.control_bytes += len(silence)
            self.bytes_blocked += len(pcm)
            self.rejected_ms += len(pcm) / 32
            self.bytes_sent += len(tail)
            return recovery + ([GateAction('audio',uid,epoch,tail,received_mono,browser_end_ms)] if tail else []) + [GateAction('audio', uid, epoch, silence, received_mono, browser_end_ms),
                    GateAction('end', uid, epoch, received_mono=received_mono, browser_end_ms=browser_end_ms)]
        if not pcm:
            # The local gate is already closed after its end action. A provider
            # acknowledgement is tracked separately; idle capture need not keep
            # the local UI in FINALIZING until its watchdog deadline.
            if self.state == GateState.FINALIZING and not self.open:
                self.state = GateState.WAITING_FOR_SPEECH
            return recovery
        if blocked or (self.settings.push_to_talk and not ptt_pressed and not self.quality.active):
            self.last_rejection = 'mute_or_echo_guard' if blocked else 'push_to_talk_released'
            self.bytes_blocked += len(pcm)
            self.rejected_ms += len(pcm) / 32
            if self.open or self.buffer.size or self.pre_roll:
                self.reset()
            self.state = GateState.GATE_CLOSED
            return recovery
        self.buffer = np.concatenate((self.buffer, np.frombuffer(pcm, dtype='<i2')))
        actions = recovery
        while self.buffer.size >= 512:
            raw = self.buffer[:512].astype(np.float32) / 32768
            self.buffer = self.buffer[512:]
            end = (received_mono if received_mono is not None else time.monotonic()) - self.buffer.size / 16000
            browser_end = browser_end_ms - self.buffer.size / 16 if browser_end_ms is not None else None
            self.raw_rms = float(np.sqrt(np.mean(raw * raw)) * 32768)
            if self.settings.enhancement != self.enhancer_kind:
                if self.settings.enhancement == 'gtcrn':
                    from .audio_enhancement import GTCRNEnhancer
                    self.enhancer = GTCRNEnhancer(self.settings.strength)
                else:self.enhancer = None
                self.enhancer_kind = self.settings.enhancement
            enhanced = raw
            if self.enhancer is not None:
                self.enhancer.strength = self.settings.strength
                dsp_started=time.perf_counter()
                enhanced, raw = self.enhancer.process(raw)
                self.enhancement_ms += (time.perf_counter()-dsp_started)*1000
                # Processed samples belong to capture 16 ms earlier, preserving
                # provider-word to browser-clock mapping and delayed final syllables.
                end -= .016
                if browser_end is not None:browser_end -= 16
                self.raw_rms = float(np.sqrt(np.mean(raw * raw))*32768)
            started = time.perf_counter()
            # Disabled neural VAD requires deliberate PTT; never silently use RMS-only gating.
            vad_input, _ = bounded_gain(enhanced, self.settings.vad_gain_cap)
            if self.settings.vad_gain_cap > 1:
                vad_input = np.clip(vad_input, -.99, .99).astype(np.float32)
            p = self.vad.probability(vad_input) if self.settings.neural else (1.0 if ptt_pressed else 0.0)
            self.inference_ms += (time.perf_counter() - started) * 1000
            self.frames += 1
            self.probability = p
            certain_noise = p < .10 and not self.open and not self.candidate_frames
            self.idle_frames = self.idle_frames + 1 if certain_noise else 0
            if self.idle_frames >= 64:
                # Long stationary noise can bias recurrent state against the next
                # short word. Refresh only after 2.048 s of certain non-speech;
                # keep the pre-roll and adaptive noise estimate intact.
                self.vad.reset()
                self.idle_frames = 0
                self.context_refreshes += 1
            if certain_noise:
                self.noise_floor = self.raw_rms if not self.noise_floor else .98*self.noise_floor + .02*self.raw_rms
            was_calibrating=self.quality.active
            self.quality.observe(raw,p,self.raw_rms,certain_noise)
            if was_calibrating:
                self.last_rejection='local_calibration'
                self.bytes_blocked+=1024;self.rejected_ms+=32
                self.state=GateState.GATE_CLOSED
                if not self.quality.active:
                    self.reset()
                continue
            # Never stack the legacy spectral filter with neural enhancement.
            processed = self.denoiser.process(raw, certain_noise) if self.settings.denoise and self.enhancer is None else enhanced
            processed, _ = bounded_gain(processed, self.settings.output_gain_cap)
            self.processed_rms = float(np.sqrt(np.mean(processed * processed)) * 32768)
            output = np.clip(processed * 32768, -32768, 32767).astype('<i2').tobytes()
            threshold = max(self.settings.threshold, .9 if playback else 0)
            start_speech = p >= threshold
            self.last_rejection = 'none' if start_speech else 'below_activation_probability'
            # Close-talk mode is explicitly optional; normal mode does not reject low amplitude.
            if self.settings.close_talk:
                start_speech = start_speech and self.raw_rms > self.noise_floor * 1.5
                if not start_speech and p >= threshold:self.last_rejection='close_talk_level'
            snr = 20*np.log10(max(self.raw_rms,1)/max(self.noise_floor,1))
            reference=self.quality.reference_speech
            foreground_enabled = self.settings.foreground_filter if self.settings.foreground_filter is not None else self.settings.profile in {'office','high_noise'}
            adaptive_enabled = self.settings.adaptive_filter if self.settings.adaptive_filter is not None else self.settings.profile=='high_noise'
            if start_speech and reference and foreground_enabled:
                ratio=.5 if self.settings.profile=='high_noise' or self.settings.close_talk else .08
                # Calibration is an optional level reference, never a voiceprint.
                foreground=self.raw_rms>=reference*ratio
                if not foreground:
                    self.foreground_rejected_frames+=1
                    self.last_rejection='calibrated_foreground_level'
                start_speech=start_speech and foreground
            manual_hold = self.settings.push_to_talk and ptt_pressed
            if manual_hold:
                start_speech = True
                self.last_rejection = 'none'
            speech = True if manual_hold else (p >= self.settings.end_threshold if self.open else start_speech)
            if speech:
                self.last_voiced_mono = end
                self.last_speech_snr = snr
                self.accepted_ms += 32
            else:
                self.rejected_ms += 32
            if not self.open:
                self.pre_roll.append((output, end, browser_end))
                if start_speech:
                    self.candidate_frames += 1
                    self.state = GateState.SPEECH_CANDIDATE
                else:
                    self.candidate_frames = 0
                    self.state = GateState.WAITING_FOR_SPEECH
                required = max(self.settings.minimum_speech_ms, 256 if playback else 0)
                if adaptive_enabled and snr<3 and p<.95:required+=32
                if manual_hold:required=32
                if self.candidate_frames * 32 < required:
                    self.bytes_blocked += 1024
                    continue
                self.utterance_id += 1
                self.open = True
                self.opened_at = time.monotonic()
                self.onset_delay_ms = self.candidate_frames * 32
                self.trailing_frames = 0
                self.state = GateState.SPEECH_ACTIVE
                actions.append(GateAction('start', self.utterance_id, self.epoch))
                for data, stamp, browser_stamp in self.pre_roll:
                    actions.append(GateAction('audio', self.utterance_id, self.epoch, data, stamp, browser_stamp))
                    self.bytes_sent += len(data)
                # Pre-roll is sent once. It must never leak into the next utterance.
                # Earlier frames were provisionally blocked while held in pre-roll.
                self.bytes_blocked = max(0, self.bytes_blocked - (len(self.pre_roll)-1)*1024)
                self.pre_roll.clear()
                continue
            if speech:
                self.trailing_frames = 0
                self.state = GateState.SPEECH_ACTIVE
            else:
                self.trailing_frames += 1
                self.state = GateState.TRAILING_SILENCE
            # Preserve the first 64 ms of trailing sound, then send controlled silence.
            if self.settings.profile=='legacy' and not self.settings.continuous_pcm and self.trailing_frames > 2:
                output = bytes(1024)
            actions.append(GateAction('audio', self.utterance_id, self.epoch, output, end, browser_end))
            self.bytes_sent += 1024
            tail_ms=self.settings.trailing_ms
            if adaptive_enabled and self.last_speech_snr<3:tail_ms+=32
            if self.trailing_frames * 32 >= tail_ms:
                self.end_delay_ms = self.trailing_frames * 32
                self.state = GateState.FINALIZING
                if self.settings.profile!='legacy':
                    # Keep the entire bounded captured tail: a resumed consonant
                    # can precede VAD's probability rise. Then explicitly supply
                    # 64 ms of controlled silence before provider finalization.
                    silence=bytes(2048)
                    actions.append(GateAction('audio',self.utterance_id,self.epoch,silence,end,browser_end))
                    self.bytes_sent+=len(silence);self.control_bytes+=len(silence)
                actions.append(GateAction('end', self.utterance_id, self.epoch, received_mono=end, browser_end_ms=browser_end))
                self.open = False
                self.candidate_frames = self.trailing_frames = 0
                self.pre_roll.clear()
                self.epoch += 1
                # Recurrent VAD context may continue across acoustic pauses. Audio buffers do not.
        return actions
