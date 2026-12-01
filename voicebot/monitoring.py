"""Privacy-conscious performance monitoring and system resource metrics."""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field


def _read_linux_mem_mb() -> float:
    """Read resident set size (MB) from /proc/self/statm on Linux."""
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as fh:
            parts = fh.read().split()
            if len(parts) >= 2:
                rss_pages = int(parts[1])
                page_size = os.sysconf("SC_PAGE_SIZE")
                return round((rss_pages * page_size) / (1024 * 1024), 2)
    except Exception:
        pass
    return 0.0


def _read_linux_load_1m() -> float:
    try:
        if hasattr(os, "getloadavg"):
            return round(os.getloadavg()[0], 2)
    except Exception:
        pass
    return 0.0


@dataclass
class MetricsCollector:
    """Thread-safe bounded metrics collector for latency and session health."""

    _lock: threading.Lock = field(default_factory=threading.Lock)
    active_sessions: int = 0
    total_sessions: int = 0
    ws_disconnects: int = 0
    total_errors: int = 0
    barge_in_count: int = 0
    dnc_suppressions: int = 0

    stt_latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    llm_latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    tts_first_audio_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    eos_to_first_audio_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    cached_eos_to_audio_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    uncached_eos_to_audio_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    browser_playback_start_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))
    barge_in_cancel_ms: deque[float] = field(default_factory=lambda: deque(maxlen=100))

    started_at: float = field(default_factory=time.time)

    def session_started(self) -> None:
        with self._lock:
            self.active_sessions += 1
            self.total_sessions += 1

    def session_ended(self, disconnected: bool = False) -> None:
        with self._lock:
            self.active_sessions = max(0, self.active_sessions - 1)
            if disconnected:
                self.ws_disconnects += 1

    def record_error(self) -> None:
        with self._lock:
            self.total_errors += 1

    def record_dnc(self) -> None:
        with self._lock:
            self.dnc_suppressions += 1

    def record_stt(self, ms: float) -> None:
        with self._lock:
            self.stt_latencies_ms.append(round(ms, 2))

    def record_llm(self, ms: float) -> None:
        with self._lock:
            self.llm_latencies_ms.append(round(ms, 2))

    def record_tts_first_audio(self, ms: float) -> None:
        with self._lock:
            self.tts_first_audio_ms.append(round(ms, 2))

    def record_eos_to_first_audio(self, ms: float, cached: bool = False) -> None:
        with self._lock:
            val = round(ms, 2)
            self.eos_to_first_audio_ms.append(val)
            if cached:
                self.cached_eos_to_audio_ms.append(val)
            else:
                self.uncached_eos_to_audio_ms.append(val)

    def record_browser_playback(self, ms: float) -> None:
        with self._lock:
            self.browser_playback_start_ms.append(round(ms, 2))

    def record_barge_in(self, ms: float) -> None:
        with self._lock:
            self.barge_in_count += 1
            self.barge_in_cancel_ms.append(round(ms, 2))

    @staticmethod
    def _avg(values: deque[float]) -> float:
        return round(sum(values) / len(values), 2) if values else 0.0

    @staticmethod
    def _dist(values: deque[float]) -> dict:
        if not values:
            return {"count": 0, "median": 0.0, "avg": 0.0, "p95": 0.0, "max": 0.0}
        arr = sorted(values)
        n = len(arr)
        mid = arr[n // 2] if n % 2 == 1 else (arr[n // 2 - 1] + arr[n // 2]) / 2.0
        p95_idx = min(n - 1, max(0, int(round(0.95 * (n - 1)))))
        return {
            "count": n,
            "median": round(mid, 1),
            "avg": round(sum(arr) / n, 1),
            "p95": round(arr[p95_idx], 1),
            "max": round(arr[-1], 1),
        }

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "uptime_seconds": round(time.time() - self.started_at, 1),
                "active_sessions": self.active_sessions,
                "total_sessions": self.total_sessions,
                "ws_disconnects": self.ws_disconnects,
                "total_errors": self.total_errors,
                "barge_in_count": self.barge_in_count,
                "dnc_suppressions": self.dnc_suppressions,
                "avg_latency_ms": {
                    "stt": self._avg(self.stt_latencies_ms),
                    "llm": self._avg(self.llm_latencies_ms),
                    "tts_first_audio": self._avg(self.tts_first_audio_ms),
                    "eos_to_first_audio": self._avg(self.eos_to_first_audio_ms),
                    "browser_playback_start": self._avg(self.browser_playback_start_ms),
                    "barge_in_cancel": self._avg(self.barge_in_cancel_ms),
                },
                "latency_distributions_ms": {
                    "cached_eos_to_audio": self._dist(self.cached_eos_to_audio_ms),
                    "uncached_eos_to_audio": self._dist(self.uncached_eos_to_audio_ms),
                    "browser_playback_start": self._dist(self.browser_playback_start_ms),
                },
                "system": {
                    "rss_mb": _read_linux_mem_mb(),
                    "load_1m": _read_linux_load_1m(),
                },
            }
