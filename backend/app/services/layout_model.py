"""
The model PyMuPDF uses to find tables on a PDF page takes about 150 MB. On a 512 MB server it cannot stay loaded next
to the embedding model, so it is loaded for a batch of pages and dropped after it.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from types import SimpleNamespace

import structlog

from app.services import memory

logger = structlog.get_logger(__name__)
_lock = threading.Lock()
_users = 0


def _use_less_memory() -> None:
    """The library's sessions keep a memory plan for every page shape: about 45 MB at the peak, same results without."""
    import onnxruntime
    import pymupdf
    pymupdf._get_layout = pymupdf._get_layout or (lambda *a, **k: None)  # importing the package would load the model now
    from pymupdf.layout.onnx import common_util

    class Options(onnxruntime.SessionOptions):
        def __init__(self):
            super().__init__()
            self.enable_mem_pattern = False

    pymupdf._get_layout = None
    common_util.ort = SimpleNamespace(SessionOptions=Options, InferenceSession=onnxruntime.InferenceSession)


@contextmanager
def tables_model():
    """Wrap every use of `page.find_tables()`. Blocking: call from a worker thread. The last user drops the model."""
    global _users
    import pymupdf
    with _lock:
        if _users == 0:
            from app.services.embeddings import get_embedding_service
            get_embedding_service().release()
            _use_less_memory()
            from pymupdf.layout import activate
            activate()
        _users += 1
    try:
        yield
    finally:
        with _lock:
            _users -= 1
            if _users == 0:
                pymupdf._get_layout = None
                pymupdf.TOOLS.store_shrink(100)  # MuPDF's own page cache
                logger.info("layout_model_released", rss_mb=round(memory.release()))
