"""Bounded synthetic metrics and truthful readiness; no HTTP listener."""
from collections import deque
import os
import re


def redact(value):
    text=str(value)
    text=re.sub(r'(?i)(authorization|api[_-]?key|pass(?:word)?|secret|token)\s*[:=]\s*[^\s&]+',r'\1=[REDACTED]',text)
    return re.sub(r'\b\+?\d[\d ()-]{8,}\d\b','[REDACTED_NUMBER]',text)[:500]


def process_memory():
    """OS process memory, including native models; no additional package required."""
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in
                ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
                 'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True);psapi=ctypes.WinDLL('psapi',use_last_error=True)
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        counter=Counters();counter.cb=ctypes.sizeof(counter)
        if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counter),counter.cb):
            return {'rss_bytes':counter.WorkingSetSize,'process_lifetime_peak_rss_bytes':counter.PeakWorkingSetSize}
    elif os.path.exists('/proc/self/statm'):
        with open('/proc/self/statm') as f:rss=int(f.read().split()[1])*os.sysconf('SC_PAGE_SIZE')
        return {'rss_bytes':rss}
    return {'rss_bytes':None}


class TelephonyMetrics:
    def __init__(self): self.processing_ms=deque(maxlen=2048); self.errors=deque(maxlen=100)
    def error(self,category): self.errors.append(redact(category))
    def readiness(self,*,media=False,providers=False,models=False):
        return {'alive':True,'simulation_ready':all((media,providers,models)),
                'external_ready':False,'reason':'external_integration_not_implemented'}
    def snapshot(self):
        import numpy as np
        a=list(self.processing_ms)
        return {'processing_ms_p50':float(np.percentile(a,50)) if a else None,
                'processing_ms_p95':float(np.percentile(a,95)) if a else None,'errors':list(self.errors)}
