"""Process memory helpers: the API runs in a 512 MB container, so ingestion hands memory back when it is done."""
from __future__ import annotations

import ctypes
import gc


def rss_mb() -> float:
    """Resident memory of this process in MB (0.0 when it cannot be read)."""
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def release() -> float:
    """Collect garbage and return freed heap pages to the OS (glibc). Returns RSS in MB afterwards."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
    return rss_mb()
