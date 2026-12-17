"""Uploads live in Postgres in production: the container disk is wiped on every restart."""
import pytest

from app.core.config import Settings
from app.services.storage import DatabaseStorageBackend


@pytest.mark.asyncio
async def test_put_get_overwrite_delete_roundtrip():
    s = DatabaseStorageBackend()
    key = "t/unit/roundtrip.pdf"
    await s.put(key, b"one", "application/pdf")
    assert await s.get(key) == b"one"
    await s.put(key, b"two")
    assert await s.get(key) == b"two"
    await s.delete(key)
    with pytest.raises(FileNotFoundError):
        await s.get(key)
    await s.delete(key)  # deleting twice is fine


@pytest.mark.asyncio
async def test_binary_content_survives():
    s = DatabaseStorageBackend()
    data = bytes(range(256)) * 4096  # 1 MiB, every byte value
    await s.put("t/unit/bin", data)
    assert await s.get("t/unit/bin") == data
    await s.delete("t/unit/bin")


def test_production_never_uses_the_container_disk():
    prod = Settings(app_env="production", app_secret_key="x" * 40, brevo_api_key="k", storage_backend="local")
    assert prod.storage_backend == "db"
    assert Settings(app_env="development", storage_backend="local").storage_backend == "local"
    assert Settings(app_env="production", app_secret_key="x" * 40, brevo_api_key="k", storage_backend="r2").storage_backend == "r2"
