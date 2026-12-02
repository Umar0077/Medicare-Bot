"""Synthetic-only bounded journal; deliberately accepts no free text or secrets."""
import json
import re
import time
from collections import deque
from pathlib import Path
from uuid import UUID


class SyntheticJournal:
    def __init__(self, path: Path | None = None, max_events=2048):
        if max_events<=0: raise ValueError('Invalid journal bound')
        self.path=Path(path) if path else None; self.events=deque(maxlen=max_events); self.closed=False
        self.max_events=max_events; self.written=0
        if self.path:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            if self.path.exists() and self.path.stat().st_size: raise ValueError('Use a new synthetic journal path')

    def record(self, call_id, event, previous, next_state, *, correlation='matched', outcome='none', cleanup='pending', error='none'):
        if self.closed: raise RuntimeError('journal_closed')
        if not isinstance(call_id,UUID) or call_id.version!=4: raise ValueError('UUIDv4 required')
        words=(event,previous,next_state,correlation,outcome,cleanup,error)
        if not all(isinstance(v,str) and re.fullmatch(r'[a-z_]{1,48}',v) for v in words): raise ValueError('Journal accepts category codes only')
        row=dict(session_id=str(call_id),timestamp=time.time(),event=event,previous=previous,next=next_state,
                 correlation=correlation,outcome=outcome,cleanup=cleanup,error=error,synthetic=True)
        if self.written>=self.max_events: raise RuntimeError('journal_capacity')
        if self.path:
            with self.path.open('a',encoding='utf-8') as f: f.write(json.dumps(row)+'\n')
        self.events.append(row); self.written+=1

    async def close(self): self.closed=True
