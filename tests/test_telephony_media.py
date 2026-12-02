import asyncio
import io
import unittest
import wave
from uuid import uuid4
import numpy as np
from telephony.audiosocket import AudioSocketParser,Frame,ProtocolError,encode,read_frames
from telephony.audio import PCMResampler,PCMFramer,pcm16,encode_pcm,mulaw_encode,mulaw_decode,SpeechDecoder,EncodedSpeech,AudioError


def wav(data,rate=16000):
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(data)
    return out.getvalue()


class AudioSocketTests(unittest.IsolatedAsyncioTestCase):
    def test_fragmentation_and_coalescing(self):
        uid=uuid4(); frames=[Frame(1,uid.bytes),Frame(0x10,bytes(320)),Frame(3,b'#'),Frame(255,b'\x01'),Frame(0)]
        wire=b''.join(encode(f) for f in frames)
        for size in (1,2,3,17,999):
            p=AudioSocketParser(); result=[]
            for i in range(0,len(wire),size): result+=p.feed(wire[i:i+size])
            self.assertEqual(result,frames); self.assertEqual(p.uuid,uid); self.assertTrue(p.ended)
    def test_invalid_frames(self):
        for data in (b'\x02\x00\x00',b'\x01\x00\x01a',b'\x01\x00\x10'+bytes(16),
                     b'\x10\xff\xff',encode(Frame(0x10,b'\0\0')),b'\x03\x00\x01X'):
            with self.subTest(data=data), self.assertRaises(ProtocolError): AudioSocketParser().feed(data)
    def test_duplicate_handshake_and_truncated_eof(self):
        p=AudioSocketParser(); data=encode(Frame(1,uuid4().bytes)); p.feed(data)
        with self.assertRaises(ProtocolError): p.feed(data)
        p=AudioSocketParser(); p.feed(data+b'\x10\x00')
        with self.assertRaises(ProtocolError): p.eof()
    def test_close_is_not_handoff_evidence(self):
        p=AudioSocketParser(); p.feed(encode(Frame(1,uuid4().bytes)))
        self.assertEqual(p.eof(),'transport_eof')
        with self.assertRaises(ProtocolError): p.feed(b'anything')
    async def test_in_memory_stream_and_timeout(self):
        r=asyncio.StreamReader(); uid=uuid4()
        r.feed_data(encode(Frame(1,uid.bytes))+encode(Frame(0)));r.feed_eof()
        result=[f async for f in read_frames(r,AudioSocketParser())]
        self.assertEqual(len(result),2)
        with self.assertRaises(TimeoutError):
            async for _ in read_frames(asyncio.StreamReader(),AudioSocketParser(),handshake_timeout=.01): pass


class AudioConversionTests(unittest.TestCase):
    def test_pcm_clipping_and_endianness(self):
        self.assertEqual(encode_pcm([-40000,1,40000]),b'\x00\x80\x01\x00\xff\x7f')
        with self.assertRaises(AudioError): pcm16(b'1')
        with self.assertRaises(AudioError): encode_pcm([float('nan')])
    def test_stateful_resampling_exact_packet_invariance(self):
        data=encode_pcm(np.random.default_rng(4).normal(0,5000,8000))
        for a,b in ((8000,16000),(16000,8000)):
            expected=PCMResampler(a,b).process(data); r=PCMResampler(a,b)
            actual=b''.join(r.process(data[i:i+202]) for i in range(0,len(data),202))
            self.assertEqual(actual,expected)
            self.assertEqual(len(actual),len(data)*b//a)
    def test_narrowband_antialias_filter(self):
        t=np.arange(16000)/16000
        low=pcm16(PCMResampler(16000,8000).process(encode_pcm(10000*np.sin(2*np.pi*1000*t))))[100:]
        high=pcm16(PCMResampler(16000,8000).process(encode_pcm(10000*np.sin(2*np.pi*6000*t))))[100:]
        self.assertLess(np.std(high),np.std(low)*.01)
    def test_silero_assembly_and_buffer_bound(self):
        f=PCMFramer(); self.assertEqual(f.push(bytes(100)),[])
        frames=f.push(bytes(1948)); self.assertEqual([len(x) for x in frames],[1024,1024])
        with self.assertRaises(AudioError): f.push(bytes(64002))
    def test_mulaw_roundtrip_and_known_silence(self):
        self.assertEqual(mulaw_encode(bytes(2)),b'\xff'); self.assertEqual(mulaw_decode(b'\xff'),bytes(2))
        x=10000*np.sin(np.arange(1600)*.2); y=pcm16(mulaw_decode(mulaw_encode(encode_pcm(x))))
        self.assertLess(np.sqrt(np.mean((x-y)**2)),200)
    def test_decode_explicit_wav_and_reject_chime(self):
        speech=EncodedSpeech(wav(bytes(3200)),'audio/wav','synthetic_fixture','SIM_VOICE')
        self.assertEqual(SpeechDecoder().decode(speech),bytes(3200))
        for bad in (EncodedSpeech(speech.data,'audio/wav','local_fallback','local_chime'),
                    EncodedSpeech(b'bad','audio/mpeg','synthetic_fixture','SIM_VOICE'),
                    EncodedSpeech(speech.data,'application/octet-stream','synthetic_fixture','SIM_VOICE'),
                    EncodedSpeech(speech.data[:-100],'audio/wav','synthetic_fixture','SIM_VOICE')):
            with self.assertRaises(AudioError): SpeechDecoder().decode(bad)
    def test_decoder_duration_bound(self):
        with self.assertRaises(AudioError): SpeechDecoder(max_seconds=1).decode(EncodedSpeech(wav(bytes(64000)),'audio/wav','fixture','voice'))
