"""Streaming upload to MinIO (the fix for the MemoryError on long clips). A stream of about 12 MiB,
in chunks that do not line up with the 5 MiB part size, comes back byte for byte, and a failed
stream leaves no half-written upload behind.

Positive control: the object reads back equal to the bytes sent. Negative control: a stream that
fails part-way leaves no object at the key.
"""

from typing import Any

import pytest
from testcontainers.minio import MinioContainer

from tests.integration.test_deletion import _storage

pytestmark = [pytest.mark.integration]

MIB = 2**20


async def _chunks(sizes: list[int], fill: bytes) -> Any:
    for size in sizes:
        yield (fill * (size // len(fill) + 1))[:size]


async def _collect(storage: Any, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.stream(key)])


async def test_a_stream_of_12_mib_reads_back_exactly(minio: MinioContainer) -> None:
    storage = _storage(minio)
    key = "work/s3-multipart/job-1/audio.wav"
    sizes = [int(3.5 * MIB), int(3.5 * MIB), int(5 * MIB)]
    expected = b"".join([(b"abcdefg" * (size // 7 + 1))[:size] for size in sizes])
    await storage.put(key, _chunks(sizes, b"abcdefg"))
    assert await _collect(storage, key) == expected


async def test_a_failed_stream_leaves_no_object(minio: MinioContainer) -> None:
    storage = _storage(minio)
    key = "work/s3-multipart/job-2/audio.wav"

    async def broken() -> Any:
        yield b"x" * (6 * MIB)
        raise RuntimeError("the stream broke")

    with pytest.raises(RuntimeError):
        await storage.put(key, broken())
    assert await storage.head(key) is None
