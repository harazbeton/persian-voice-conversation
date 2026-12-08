"""First-run measurement: per-stage timings and RAM, measured for real.

Timings use time.perf_counter. RAM is read from the operating system
(Windows: GlobalMemoryStatusEx through ctypes; Linux: /proc/meminfo).
No extra dependency. On the user's old hardware (Pentium E5700, 6 GB RAM)
these numbers decide whether Ava stays or Piper takes over.
"""

import ctypes
import os
import time


class Timer:
    """Simple named timer."""

    def __init__(self):
        self.marks = {}
        self._starts = {}

    def start(self, name):
        self._starts[name] = time.perf_counter()

    def stop(self, name):
        if name in self._starts:
            self.marks[name] = round(time.perf_counter() - self._starts.pop(name), 2)

    def as_dict(self):
        return dict(self.marks)


def ram_mb():
    """Return (total_mb, available_mb) or (None, None) when unreadable."""
    try:
        if os.name == "nt":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return (
                round(status.ullTotalPhys / 1024 / 1024),
                round(status.ullAvailPhys / 1024 / 1024),
            )
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            mem = {}
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    mem[parts[0].rstrip(":")] = int(parts[1])
        total = mem.get("MemTotal", 0) // 1024
        avail = mem.get("MemAvailable", 0) // 1024
        return (total, avail) if total else (None, None)
    except Exception:
        return (None, None)
