"""Bounded mono PCM conversion; independent of browser capture and playback."""
from dataclasses import dataclass
import io
import wave
import numpy as np
import miniaudio


class AudioError(ValueError): pass


def pcm16(data: bytes) -> np.ndarray:
    if len(data)%2: raise AudioError('odd_pcm_length')
    return np.frombuffer(data,dtype='<i2')


def encode_pcm(samples):
    values=np.asarray(samples,dtype=np.float64)
    if not np.all(np.isfinite(values)): raise AudioError('nonfinite_pcm')
    return np.rint(np.clip(values,-32768,32767)).astype('<i2').tobytes()


class PCMResampler:
    """Streaming 2:1 / 1:2 windowed-sinc FIR; fixed 31 high-rate sample delay.

    Retains FIR and decimation phase across calls. No independent per-packet
    resampling or extrapolated last sample. No implicit flush padding.
    """
    def __init__(self, source_rate,target_rate,max_samples=32000):
        if source_rate not in (8000,16000) or target_rate not in (8000,16000): raise AudioError('unsupported_rate')
        self.source=source_rate; self.target=target_rate; self.max_samples=max_samples
        n=np.arange(63)-31
        h=2*.225*np.sinc(2*.225*n)*np.hamming(63); self.kernel=h/h.sum()
        self.tail=np.zeros(62); self.position=0; self.closed=False

    def process(self,data):
        if self.closed: raise AudioError('resampler_closed')
        x=pcm16(data).astype(np.float64)
        if len(x)>self.max_samples: raise AudioError('resampler_input_bound')
        if not len(x) or self.source==self.target: return data
        if self.target>self.source:
            up=np.zeros(len(x)*2); up[::2]=x; x=up
        joined=np.concatenate((self.tail,x)); y=np.convolve(joined,self.kernel,'valid')
        self.tail=joined[-62:].copy()
        if self.target>self.source: y*=2
        else: y=y[(np.arange(len(y))+self.position)%2==0]
        self.position+=len(x)
        return encode_pcm(y)

    async def close(self): self.tail.fill(0); self.closed=True


class PCMFramer:
    def __init__(self,samples=512,max_bytes=64000):
        self.bytes=samples*2; self.max_bytes=max_bytes; self.buffer=bytearray(); self.closed=False
    def push(self,data):
        pcm16(data)
        if self.closed or len(self.buffer)+len(data)>self.max_bytes: raise AudioError('frame_buffer_bound')
        self.buffer.extend(data); frames=[]
        while len(self.buffer)>=self.bytes:
            frames.append(bytes(self.buffer[:self.bytes])); del self.buffer[:self.bytes]
        return frames
    def finish(self):
        if not self.buffer: return []
        frame=bytes(self.buffer)+bytes(self.bytes-len(self.buffer)); self.buffer.clear(); return [frame]
    async def close(self): self.buffer.clear(); self.closed=True


def mulaw_encode(data):
    x=pcm16(data).astype(np.int32); sign=np.where(x<0,0x80,0); x=np.minimum(np.abs(x),32635)+132
    exponent=np.floor(np.log2(x)).astype(np.int32)-7
    mantissa=(x>>(exponent+3))&15
    return ((~(sign|(exponent<<4)|mantissa))&255).astype(np.uint8).tobytes()


def mulaw_decode(data):
    u=(~np.frombuffer(data,np.uint8)).astype(np.uint8).astype(np.int32)
    magnitude=(((u&15)<<3)+132)<<((u>>4)&7)
    samples=np.where(u&128,132-magnitude,magnitude-132)
    return encode_pcm(samples)


@dataclass(frozen=True)
class EncodedSpeech:
    data: bytes
    content_type: str
    provider: str
    voice: str
    failed: bool = False


class SpeechDecoder:
    """Bounded complete encoded segments; not a general arbitrary MP3-byte stream.

    Existing TTS yields independently decodable segments. Decoding is bounded by
    encoded size and decoded duration. Future providers must honor this contract.
    """
    def __init__(self,max_encoded=512000,max_seconds=15):
        self.max_encoded=max_encoded; self.max_samples=16000*max_seconds; self.closed=False

    def decode(self,speech):
        if self.closed: raise AudioError('decoder_closed')
        if speech.failed or speech.provider=='local_fallback' or speech.voice=='local_chime': raise AudioError('synthesis_failed')
        data=speech.data
        if not data or len(data)>self.max_encoded: raise AudioError('encoded_size_bound')
        if speech.content_type=='audio/wav':
            if not data.startswith(b'RIFF') or data[8:12]!=b'WAVE': raise AudioError('wav_signature')
            try:
                with wave.open(io.BytesIO(data)) as w:
                    if w.getnchannels()!=1 or w.getsampwidth()!=2 or w.getcomptype()!='NONE': raise AudioError('unsupported_wav')
                    if w.getnframes()/w.getframerate()>self.max_samples/16000: raise AudioError('decoded_duration_bound')
                    if len(w.readframes(w.getnframes()))!=w.getnframes()*2: raise AudioError('truncated_wav')
            except (wave.Error,EOFError) as exc: raise AudioError('corrupted_wav') from exc
        elif speech.content_type=='audio/mpeg':
            if not (data.startswith(b'ID3') or len(data)>1 and data[0]==255 and data[1]&224==224): raise AudioError('mp3_signature')
        else: raise AudioError('unsupported_content_type')
        try:
            chunks=[]; count=0
            for chunk in miniaudio.stream_memory(data,output_format=miniaudio.SampleFormat.SIGNED16,nchannels=1,sample_rate=16000,frames_to_read=1024):
                count+=len(chunk)
                if count>self.max_samples: raise AudioError('decoded_duration_bound')
                chunks.append(np.asarray(chunk,dtype='<i2').tobytes())
            if not count: raise AudioError('empty_decoded_audio')
            return b''.join(chunks)
        except AudioError: raise
        except Exception as exc: raise AudioError('decode_failed') from exc

    async def close(self): self.closed=True
