"""How much physical memory is free right now, without another library: on Windows from
``GlobalMemoryStatusEx``, on Linux from ``/proc/meminfo`` (``MemAvailable``), elsewhere from
``os.sysconf`` where it says; None when it cannot be found out."""
from __future__ import annotations

import os
import sys


def _windows() -> int | None:
    import ctypes
    from ctypes import wintypes

    class _Status(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = _Status()
    status.dwLength = ctypes.sizeof(_Status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.ullAvailPhys)


def _meminfo() -> int | None:
    with open("/proc/meminfo", encoding="ascii") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    return None


def _sysconf() -> int | None:
    pages, size = os.sysconf("SC_AVPHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
    return int(pages) * int(size) if pages > 0 and size > 0 else None


def free_bytes() -> int | None:
    """The physical memory free now, in bytes; None when it cannot be found out."""
    ways = [_windows] if sys.platform == "win32" else [_meminfo, _sysconf]
    for way in ways:
        try:
            free = way()
        except (OSError, ValueError, AttributeError, KeyError):
            continue
        if free is not None and free > 0:
            return free
    return None
