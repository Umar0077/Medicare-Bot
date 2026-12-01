"""Bounded monotonic pipeline trace; browser durations stay in the browser clock."""
from collections import deque
import time


class PipelineTrace:
    def __init__(self):
        self.started = time.monotonic()
        self.events = deque(maxlen=160)

    def mark(self, event, turn_id=0, generation_id=0, **fields):
        row = {"event": event, "server_ms": round((time.monotonic()-self.started)*1000, 3),
               "turn_id": turn_id, "generation_id": generation_id, **fields}
        self.events.append(row)
        return row


def elapsed_ms(start, end=None):
    return max(0.0, ((time.monotonic() if end is None else end)-start)*1000) if start is not None else None
