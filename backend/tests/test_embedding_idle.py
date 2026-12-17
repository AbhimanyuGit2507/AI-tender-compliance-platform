"""The embedding model (~180 MB) is handed back when nobody has used it for a while; it reloads on the next use."""
import pytest

from app.services.embeddings import EmbeddingService


def test_idle_model_is_unloaded_but_a_busy_one_is_not(monkeypatch):
    svc = EmbeddingService()
    svc._fastembed_model = object()
    svc._last_used = 1000.0
    monkeypatch.setattr("app.services.embeddings.time.monotonic", lambda: 1100.0)
    assert svc.release_if_idle(300) is False and svc._fastembed_model is not None
    monkeypatch.setattr("app.services.embeddings.time.monotonic", lambda: 1400.0)
    assert svc.release_if_idle(300) is True and svc._fastembed_model is None
    assert svc.release_if_idle(300) is False  # nothing left to release


@pytest.mark.asyncio
async def test_using_the_model_marks_it_busy(monkeypatch):
    svc = EmbeddingService()

    class Model:
        def embed(self, texts, batch_size=8):
            import numpy as np
            return [np.zeros(384) for _ in texts]

    svc._fastembed_model = Model()
    monkeypatch.setattr("app.services.embeddings.time.monotonic", lambda: 5000.0)
    await svc.embed_texts(["x"])
    assert svc._last_used == 5000.0
