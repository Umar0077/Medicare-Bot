"""Local streaming enhancement; no audio storage or remote inference."""
from pathlib import Path
import hashlib
import threading
import numpy as np

ASSETS = Path(__file__).resolve().parent.parent / 'assets'
GTCRN_HASH = 'b4718df6228e7bdf1a8a435cf98f838636eb2fd331acabf86ba87c5192ebcb87'
_model = None
_lock = threading.Lock()


def gtcrn_model():
    global _model
    with _lock:
        if _model is None:
            import onnxruntime as ort
            path = ASSETS/'gtcrn/gtcrn_simple.onnx'
            if hashlib.sha256(path.read_bytes()).hexdigest() != GTCRN_HASH:
                raise ValueError('GTCRN checksum mismatch')
            options = ort.SessionOptions()
            options.intra_op_num_threads = options.inter_op_num_threads = 1
            _model = ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])
    return _model


class GTCRNEnhancer:
    """16 kHz causal sqrt-Hann STFT: 512 window, 256 hop, 16 ms delay.

    Recurrent caches and overlap-add are session-local. Strength is a blend with
    the time-aligned dry signal, not a second aggressive denoiser.
    """
    delay_samples = 256
    def __init__(self, strength='balanced'):
        self.model = gtcrn_model()
        self.strength = strength
        self.window = np.sqrt(.5-.5*np.cos(2*np.pi*np.arange(512)/512)).astype(np.float32)
        self.reset()

    def reset(self):
        self.conv = np.zeros((2,1,16,16,33),np.float32)
        self.tra = np.zeros((2,3,1,1,16),np.float32)
        self.inter = np.zeros((2,1,33,16),np.float32)
        self.previous = np.zeros(256,np.float32)
        self.overlap = np.zeros(256,np.float32)

    def process(self, frame):
        if frame.shape != (512,): raise ValueError('Expected 512 samples at 16 kHz')
        wet=[];dry=[]
        for hop in (frame[:256],frame[256:]):
            x=np.concatenate((self.previous,hop))
            spectrum=np.fft.rfft(x*self.window)
            mix=np.stack((spectrum.real,spectrum.imag),axis=-1)[None,:,None,:].astype(np.float32)
            y,self.conv,self.tra,self.inter=self.model.run(None,{'mix':mix,'conv_cache':self.conv,'tra_cache':self.tra,'inter_cache':self.inter})
            reconstructed=np.fft.irfft(y[0,:,0,0]+1j*y[0,:,0,1],n=512).astype(np.float32)*self.window
            wet.append(self.overlap+reconstructed[:256]);dry.append(self.previous.copy())
            self.overlap=reconstructed[256:].copy();self.previous=hop.copy()
        wet=np.concatenate(wet);dry=np.concatenate(dry)
        amount={'light':.35,'balanced':.65,'strong':.9}[self.strength]
        return (dry*(1-amount)+wet*amount).astype(np.float32),dry


def rnnoise_benchmark(audio):
    """Native RNNoise v0.2, 48 kHz/480 frames, offline resampling for comparison.

    This comparison utility is not selected automatically for application use.
    """
    import ctypes
    import miniaudio
    lib=ctypes.CDLL(str(ASSETS/'rnnoise/rnnoise.dll'))
    ptr=ctypes.POINTER(ctypes.c_float)
    lib.rnnoise_create.argtypes=[ctypes.c_void_p];lib.rnnoise_create.restype=ctypes.c_void_p
    lib.rnnoise_destroy.argtypes=[ctypes.c_void_p];lib.rnnoise_destroy.restype=None
    lib.rnnoise_process_frame.argtypes=[ctypes.c_void_p,ptr,ptr];lib.rnnoise_process_frame.restype=ctypes.c_float
    lib.rnnoise_get_frame_size.restype=ctypes.c_int
    if lib.rnnoise_get_frame_size()!=480:raise ValueError('Unexpected RNNoise frame size')
    fmt=miniaudio.SampleFormat.FLOAT32
    raw=miniaudio.convert_frames(fmt,1,16000,audio.astype(np.float32).tobytes(),fmt,1,48000)
    up=np.frombuffer(raw,np.float32);out=[];state=lib.rnnoise_create(None)
    if not state:raise MemoryError('RNNoise state allocation failed')
    try:
        for i in range(0,len(up),480):
            block=np.zeros(480,np.float32);block[:len(up[i:i+480])]=up[i:i+480]*32768
            lib.rnnoise_process_frame(state,block.ctypes.data_as(ptr),block.ctypes.data_as(ptr))
            out.append(block/32768)
    finally:lib.rnnoise_destroy(state)
    down=miniaudio.convert_frames(fmt,1,48000,np.concatenate(out).astype(np.float32).tobytes(),fmt,1,16000)
    return np.frombuffer(down,np.float32).copy()
