"""Observation-only AMI parser and synthetic event normalization. No socket client."""
from collections import defaultdict
from uuid import UUID
from .models import CallEvent


class AMIError(ValueError): pass


class AMIParser:
    def __init__(self,max_message=8192,max_fields=128):
        self.buffer=bytearray(); self.max_message=max_message; self.max_fields=max_fields
    def feed(self,data):
        if len(data)>self.max_message*32: raise AMIError('input_batch_bound')
        messages=[]
        for byte in data:
            self.buffer.append(byte)
            if len(self.buffer)>self.max_message: self.buffer.clear(); raise AMIError('message_bound')
            if not self.buffer.endswith(b'\r\n\r\n'): continue
            raw=bytes(self.buffer[:-4]); self.buffer.clear(); fields=defaultdict(list)
            lines=raw.split(b'\r\n')
            if len(lines)>self.max_fields: raise AMIError('field_bound')
            for line in lines:
                if line.startswith(b'Asterisk Call Manager/'): continue
                if b': ' not in line: raise AMIError('malformed_field')
                key,value=line.split(b': ',1)
                try: key=key.decode('ascii');value=value.decode('ascii')
                except UnicodeDecodeError as exc: raise AMIError('non_ascii') from exc
                if not key or any(c.isspace() for c in key): raise AMIError('invalid_key')
                fields[key].append(value)
            messages.append(dict(fields))
        return messages
    def eof(self):
        if self.buffer: raise AMIError('truncated_message')


class AMIObserver:
    """Synthetic fixtures supply UUIDv4 EventID; raw content is never journaled.

    Real AMI does not guarantee such an ID. A production ingestion/reconciliation
    design is intentionally pending; no real event is claimed uniquely identified.
    """
    kinds={'Newchannel':'channel','Newstate':'answer','BridgeEnter':'bridge_enter',
           'BridgeLeave':'bridge_leave','ConfbridgeJoin':'conference_join','MeetmeJoin':'conference_join',
           'Hangup':'caller_hangup','VarSet':'variable','Rename':'channel_change',
           'ConnectionGap':'connection_gap','Reconciled':'reconciled','Error':'error'}
    def __init__(self,registry): self.registry=registry
    def normalize(self,message):
        def one(key,required=True):
            values=message.get(key,[])
            if len(values)!=1:
                if not values and not required: return None
                raise AMIError('missing_or_ambiguous_field')
            return values[0]
        name=one('Event'); pbx=one('PBX'); channel=one('Uniqueid')
        identity=self.registry.correlate(pbx,channel=channel,linked=one('Linkedid',False))
        if name not in self.kinds: raise AMIError('unsupported_event')
        kind=self.kinds[name]
        # Only the registered primary caller leg proves caller disconnect.
        if name=='Hangup' and channel!=identity.channel: kind='channel_hangup'
        if name=='Newstate' and one('ChannelStateDesc',False)!='Up': kind='channel'
        return CallEvent(UUID(one('EventID')),identity.internal_id,kind,float(one('Timestamp')),pbx,identity.channel,
                         answered=one('ChannelStateDesc',False)=='Up')


class FakeAMIServer:
    """In-memory read stream only; intentionally has no send/action API."""
    def __init__(self,chunks): self.chunks=chunks
    async def events(self,parser):
        import asyncio
        for chunk in self.chunks:
            await asyncio.sleep(0)
            for message in parser.feed(chunk): yield message
        parser.eof()
