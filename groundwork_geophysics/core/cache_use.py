"""When a file of the cache was last used, for a cache limit (``core.cache_files``): the files
used longest ago go first. Windows often does not keep access times, so a file taken from the
cache gets its modification time set to now, once per file and session, and only while a
limit is set: without one, nothing here touches a file."""
from __future__ import annotations

import os
import threading

_limited = False
_touched: set[str] = set()
_lock = threading.Lock()


def set_limited(on: bool) -> None:
    """Whether a cache limit is set (``core.cache_files.limit_bytes``)."""
    global _limited
    _limited = bool(on)


def note_use(path) -> None:
    """``path`` was just taken from the cache (any thread; never raises)."""
    if not _limited:
        return
    key = str(path)
    with _lock:
        if key in _touched:
            return
        _touched.add(key)
    try:
        os.utime(key)
    except OSError:
        pass
