"""Incremental Asterisk AudioSocket framing. No listener is started here.

Reference: https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/
The protocol supports more rates; this adapter deliberately admits only 8/16 kHz.
"""
from dataclasses import dataclass
import asyncio
import struct
from uuid import UUID


class ProtocolError(ValueError): pass


@dataclass(frozen=True)
class Frame:
    kind: int
    payload: bytes = b''
    @property
    def sample_rate(self): return {0x10:8000,0x12:16000}.get(self.kind)


def validate(frame, max_payload=4096):
    kind,payload=frame.kind,frame.payload
    if kind not in {0,1,3,0x10,0x12,0xff}: raise ProtocolError('unsupported_type')
    if len(payload)>max_payload: raise ProtocolError('oversized_payload')
    if kind==0 and payload: raise ProtocolError('termination_payload')
    if kind==1:
        if len(payload)!=16: raise ProtocolError('invalid_uuid_length')
        uid=UUID(bytes=payload)
        if uid.int==0 or uid.variant!='specified in RFC 4122': raise ProtocolError('invalid_uuid')
    if kind==3 and (len(payload)!=1 or payload not in [bytes([x]) for x in b'0123456789ABCD*#']):
        raise ProtocolError('invalid_dtmf')
    if kind in (0x10,0x12) and (not payload or len(payload)%2): raise ProtocolError('invalid_pcm_length')


def encode(frame, max_payload=4096):
    validate(frame,max_payload)
    return struct.pack('!BH',frame.kind,len(frame.payload))+frame.payload


class AudioSocketParser:
    def __init__(self,max_payload=4096,require_handshake=True):
        if not 16<=max_payload<=65535: raise ValueError('Invalid frame bound')
        self.max_payload=max_payload; self.require_handshake=require_handshake
        self.buffer=bytearray(); self.uuid=None; self.ended=False; self.failed=False

    def feed(self, data: bytes):
        if len(data)>max(65536,self.max_payload*32): raise ProtocolError('input_batch_bound')
        if self.failed or self.ended:
            if data: raise ProtocolError('data_after_close')
            return []
        result=[]
        try:
            # Never retain an arbitrarily large TCP read: consume one frame at a time.
            offset=0
            while offset<len(data):
                target=3 if len(self.buffer)<3 else 3+int.from_bytes(self.buffer[1:3],'big')
                count=min(target-len(self.buffer),len(data)-offset)
                self.buffer.extend(data[offset:offset+count]); offset+=count
                if len(self.buffer)<3: continue
                kind,size=struct.unpack('!BH',self.buffer[:3])
                if size>self.max_payload: raise ProtocolError('oversized_payload')
                if len(self.buffer)<size+3: continue
                frame=Frame(kind,bytes(self.buffer[3:])); validate(frame,self.max_payload); self.buffer.clear()
                if self.require_handshake and self.uuid is None and kind!=1: raise ProtocolError('missing_handshake')
                if kind==1:
                    if self.uuid is not None: raise ProtocolError('duplicate_handshake')
                    self.uuid=UUID(bytes=frame.payload)
                if kind==0: self.ended=True
                result.append(frame)
                if self.ended and offset<len(data): raise ProtocolError('data_after_close')
            return result
        except Exception:
            self.failed=True; self.buffer.clear(); raise

    def eof(self):
        if self.buffer: raise ProtocolError('truncated_frame')
        if self.require_handshake and self.uuid is None: raise ProtocolError('missing_handshake')
        self.ended=True
        return 'transport_eof'  # Not evidence of caller hangup or successful handoff.


async def read_frames(reader, parser, handshake_timeout=5.0,idle_timeout=30.0):
    """Works with asyncio.StreamReader, including an in-memory synthetic reader."""
    loop=asyncio.get_running_loop(); deadline=loop.time()+handshake_timeout
    while not parser.ended:
        timeout=idle_timeout if parser.uuid else deadline-loop.time()
        if timeout<=0: raise TimeoutError('handshake_timeout')
        data=await asyncio.wait_for(reader.read(min(4096,parser.max_payload+3)),timeout)
        if not data:
            parser.eof(); return
        for frame in parser.feed(data): yield frame
