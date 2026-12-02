"""Checks offline buffering experiments without enabling them in the browser."""
import unittest
from dataclasses import replace
import numpy as np
from scripts.benchmark_initial_words import CandidateBufferMic
from voicebot.smart_mic import SmartMicrophone, pipeline_settings


class SequenceVAD:
    def __init__(self, probabilities):
        self.values=iter(probabilities)
    def probability(self, frame):return next(self.values,0)
    def reset(self):pass


def frame(index):
    return np.full(512,index+1,dtype='<i2').tobytes()


class InitialWordExperimentsTests(unittest.TestCase):
    def test_extended_preroll_preserves_pcm_once_without_delaying_confirmation(self):
        streams=[]
        for ms in (300,640):
            mic=SmartMicrophone(replace(pipeline_settings(),pre_roll_ms=ms),
                                vad=SequenceVAD([.3]*12+[.9]*8))
            actions=[];starts=[]
            for i in range(20):
                got=mic.process(frame(i),(i+1)*.032,(i+1)*32)
                if any(a.kind=='start' for a in got):starts.append(i)
                actions.extend(a for a in got if a.kind=='audio')
            streams.append((starts,actions))
        self.assertEqual(streams[0][0],streams[1][0])
        self.assertEqual(streams[1][0],[15])
        self.assertEqual(b''.join(a.pcm for a in streams[1][1]),b''.join(frame(i) for i in range(20)))
        self.assertEqual([a.browser_end_ms for a in streams[1][1]],[(i+1)*32 for i in range(20)])
        self.assertLess(len(streams[0][1]),len(streams[1][1]))

    def test_candidate_buffer_does_not_bypass_confirmation(self):
        mic=CandidateBufferMic(pipeline_settings(),vad=SequenceVAD([.3]*12+[.9]*4))
        for i in range(15):self.assertEqual(mic.process(frame(i),i*.032,i*32),[])
        actions=mic.process(frame(15),.48,480)
        self.assertEqual(sum(a.kind=='start' for a in actions),1)
        self.assertEqual(b''.join(a.pcm for a in actions if a.kind=='audio'),b''.join(frame(i) for i in range(16)))

    def test_candidate_storage_bounded_and_echo_guard_clears_it(self):
        mic=CandidateBufferMic(pipeline_settings(),vad=SequenceVAD([.3]*200))
        for i in range(100):self.assertEqual(mic.process(frame(i)),[])
        self.assertLessEqual(len(mic.pre_roll),32)
        self.assertEqual(mic.process(frame(100),blocked=True),[])
        self.assertFalse(mic.pre_roll)
        self.assertFalse(mic.open)

    def test_short_pause_can_zero_resumed_pcm_inside_open_gate(self):
        mic=SmartMicrophone(pipeline_settings(),vad=SequenceVAD([.9]*4+[0]*4+[.9]*4))
        audio=[]
        for i in range(12):audio.extend(a for a in mic.process(frame(i),i*.032,i*32) if a.kind=='audio')
        self.assertEqual(len(audio),12)
        self.assertEqual(audio[6].pcm,bytes(1024))
        self.assertEqual(audio[7].pcm,bytes(1024))
        self.assertEqual(audio[8].pcm,frame(8))
