"""Explicit bounded admission and global queue budget, with idempotent release."""
import threading


class CapacityExceeded(RuntimeError): pass


class Capacity:
    def __init__(self, config):
        self.config=config; self.lock=threading.RLock()
        self.pending=set(); self.active=set(); self.providers=set(); self.queued=0
        self.peak_active=0; self.peak_queued=0

    def reserve(self, owner):
        with self.lock:
            if owner in self.pending or owner in self.active: raise CapacityExceeded('duplicate_owner')
            if len(self.pending)>=self.config.max_pending: raise CapacityExceeded('pending_capacity')
            self.pending.add(owner)

    def activate(self, owner):
        with self.lock:
            if owner not in self.pending: raise CapacityExceeded('not_reserved')
            if len(self.active)>=self.config.max_sessions or len(self.providers)>=self.config.provider_budget:
                self.pending.discard(owner); raise CapacityExceeded('session_capacity')
            self.pending.remove(owner); self.active.add(owner); self.providers.add(owner)
            self.peak_active=max(self.peak_active,len(self.active))

    def acquire_frame(self):
        with self.lock:
            if self.queued>=self.config.global_queue_frames: raise CapacityExceeded('global_queue_capacity')
            self.queued+=1
            self.peak_queued=max(self.peak_queued,self.queued)

    def release_frame(self):
        with self.lock: self.queued=max(0,self.queued-1)

    def release_ai(self, owner):
        with self.lock: self.providers.discard(owner)

    def release(self, owner):
        with self.lock:
            self.pending.discard(owner); self.active.discard(owner); self.providers.discard(owner)

    def snapshot(self):
        with self.lock: return dict(active=len(self.active),pending=len(self.pending),providers=len(self.providers),queued=self.queued)
