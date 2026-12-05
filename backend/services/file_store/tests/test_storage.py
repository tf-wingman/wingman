import hashlib

import pytest
from file_store.file_storage.storage import DiskStorage, stage_upload
from wingman_wire.errors import ApiError


async def chunks(value):
    yield value[:2]
    yield value[2:]


async def test_disk_publication_preserves_original_and_cleans_bad_upload(tmp_path):
    storage = DiskStorage(tmp_path)
    value = b"abc"
    hash = hashlib.sha256(value).hexdigest()
    stage = await stage_upload(chunks(value), tmp_path, hash, 3)
    try:
        assert not storage.path(hash).exists()
        assert storage.publish(stage, hash)
        assert not storage.publish(stage, hash)
        assert storage.path(hash).read_bytes() == value
    finally:
        stage.path.unlink()
    with pytest.raises(ApiError) as error:
        await stage_upload(chunks(b"bad"), tmp_path, hash, 3)
    assert error.value.body.code == "checksum_mismatch"
    assert not list(tmp_path.glob("upload-*"))


async def test_interrupted_staging_never_publishes(tmp_path):
    async def interrupted():
        yield b"partial"
        raise ConnectionError("Connection lost")

    with pytest.raises(ConnectionError):
        await stage_upload(interrupted(), tmp_path, "a" * 64, None)
    assert not list(tmp_path.iterdir())


def test_storage_paths_reject_untrusted_hashes(tmp_path):
    storage = DiskStorage(tmp_path)
    with pytest.raises(ValueError):
        storage.path("../../outside")
