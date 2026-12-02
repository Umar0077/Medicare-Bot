"""No peer can select a conversation using an agent name alone."""
import threading
import time
from dataclasses import replace
from uuid import uuid4
from .models import synthetic_id


class CorrelationError(ValueError): pass


class CallRegistry:
    def __init__(self, capacity, clock=time.monotonic, *, agent_roster=None, available_agents=()):
        self.capacity=capacity; self.clock=clock; self.lock=threading.RLock(); self.entries={}; self.media={}
        self.roster=None if agent_roster is None else frozenset(agent_roster)
        self.available=set(available_agents)
        if self.roster is not None:
            if not 1<=len(self.roster)<=49: raise ValueError('agent_inventory_bound')
            for agent in self.roster: synthetic_id(agent)
            if not self.available<=self.roster: raise ValueError('unknown_available_agent')
        elif self.available: raise ValueError('availability_requires_inventory')

    def set_available(self, agent, available):
        with self.lock:
            if self.roster is None or agent not in self.roster: raise CorrelationError('unknown_agent')
            if available: self.available.add(agent)
            else: self.available.discard(agent)

    def allocate(self, identity):
        """Atomically choose one explicitly available fictional slot and reserve it."""
        with self.lock:
            if self.roster is None: raise CorrelationError('inventory_required')
            busy={r['identity'].agent for r in self.entries.values()}
            free=sorted(self.available-busy)
            if not free: raise CorrelationError('no_available_agent')
            identity=replace(identity,agent=free[0])
            return identity,self.expect(identity)

    def expect(self, identity):
        with self.lock:
            if identity.internal_id in self.entries or identity.media_id in self.media: raise CorrelationError('duplicate_identity')
            if self.roster is not None and identity.agent not in self.available: raise CorrelationError('agent_not_available')
            for row in self.entries.values():
                other=row['identity']
                if (other.pbx,other.native_call)==(identity.pbx,identity.native_call): raise CorrelationError('duplicate_native_call')
                if (other.pbx,other.agent)==(identity.pbx,identity.agent): raise CorrelationError('agent_already_owned')
            self.capacity.reserve(identity.internal_id)
            token=uuid4()
            self.entries[identity.internal_id]={'identity':identity,'token':token,'connected':False,'created':self.clock(),'touched':self.clock(),'channels':{identity.channel}}
            self.media[identity.media_id]=identity.internal_id
            return token

    def connect(self, media_id, owner):
        with self.lock:
            call=self.media.get(media_id); row=self.entries.get(call)
            if not row or row['token']!=owner: raise CorrelationError('unmatched_owner')
            if row['connected']: raise CorrelationError('duplicate_connection')
            if self.clock()-row['created']>self.capacity.config.initialization_timeout:
                self.release(call,owner); raise CorrelationError('initialization_timeout')
            try: self.capacity.activate(call)
            except Exception:
                self.release(call,owner); raise
            row['connected']=True; row['touched']=self.clock()
            return row['identity']

    def touch(self, call, owner):
        with self.lock:
            row=self.entries.get(call)
            if not row or row['token']!=owner: raise CorrelationError('unmatched_owner')
            row['touched']=self.clock()

    def correlate(self, pbx, *, channel=None, linked=None, native_call=None):
        with self.lock:
            if not any((channel,linked,native_call)): raise CorrelationError('missing_identity')
            matches=[r['identity'] for r in self.entries.values() if r['identity'].pbx==pbx
                     and (channel is None or channel in r['channels'])
                     and (linked is None or r['identity'].linked==linked)
                     and (native_call is None or r['identity'].native_call==native_call)]
            if len(matches)!=1: raise CorrelationError('ambiguous_or_unmatched')
            return matches[0]

    def add_channel(self, call, owner, channel):
        from .models import synthetic_id
        synthetic_id(channel)
        with self.lock:
            row=self.entries.get(call)
            if not row or row['token']!=owner: raise CorrelationError('unmatched_owner')
            if len(row['channels'])>=16: raise CorrelationError('channel_limit')
            row['channels'].add(channel)

    def release(self, call, owner):
        with self.lock:
            row=self.entries.get(call)
            if row is None: return
            if row['token']!=owner: raise CorrelationError('unmatched_owner')
            self.media.pop(row['identity'].media_id,None); self.entries.pop(call); self.capacity.release(call)

    def expire(self):
        with self.lock:
            expired=[]
            for call,row in list(self.entries.items()):
                limit=self.capacity.config.idle_timeout if row['connected'] else self.capacity.config.initialization_timeout
                if self.clock()-row['touched']>limit:
                    expired.append(call); self.release(call,row['token'])
            return expired
