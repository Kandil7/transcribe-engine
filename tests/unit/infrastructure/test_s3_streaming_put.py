"""Streaming upload to S3 (the fix for the MemoryError on long clips). A stream goes up as a
multipart upload in parts of at least 5 MiB, and is never joined into one buffer.

A fake client records the calls. Positive controls: parts are cut at 5 MiB and completed in order;
bytes still use one put. Negative controls: a failed part aborts the upload and is reported as
transient; an empty stream still makes one (empty) part.
"""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from botocore.exceptions import ClientError

from transcribe_engine.domain.errors import TransientError
from transcribe_engine.infrastructure.storage.s3 import MIN_PART_BYTES, S3ObjectStorage

MIB = 2**20


class FakeS3:
    def __init__(self, fail_part: int | None = None) -> None:
        self.fail_part = fail_part
        self.put_calls: list[dict[str, Any]] = []
        self.part_sizes: list[int] = []
        self.completed: list[dict[str, Any]] | None = None
        self.aborted = False

    def put_object(self, **kwargs: Any) -> None:
        self.put_calls.append(kwargs)

    def create_multipart_upload(self, **kwargs: Any) -> dict[str, str]:
        return {"UploadId": "upload-1"}

    def upload_part(self, **kwargs: Any) -> dict[str, str]:
        number = int(kwargs["PartNumber"])
        if number == self.fail_part:
            error = {
                "Error": {"Code": "InternalError"},
                "ResponseMetadata": {"HTTPStatusCode": 500},
            }
            raise ClientError(error, "UploadPart")
        self.part_sizes.append(len(kwargs["Body"]))
        return {"ETag": f"etag-{number}"}

    def complete_multipart_upload(self, **kwargs: Any) -> None:
        self.completed = kwargs["MultipartUpload"]["Parts"]

    def abort_multipart_upload(self, **kwargs: Any) -> None:
        self.aborted = True


async def _stream(sizes: list[int]) -> AsyncIterator[bytes]:
    for size in sizes:
        yield b"x" * size


async def test_a_stream_is_uploaded_in_parts_of_at_least_five_mib() -> None:
    client = FakeS3()
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    await storage.put("work/t/j/audio.wav", _stream([6 * MIB, 6 * MIB, 1 * MIB]))
    assert client.put_calls == []
    assert client.part_sizes == [6 * MIB, 6 * MIB, 1 * MIB]
    assert client.completed == [
        {"ETag": "etag-1", "PartNumber": 1},
        {"ETag": "etag-2", "PartNumber": 2},
        {"ETag": "etag-3", "PartNumber": 3},
    ]


async def test_bytes_still_use_one_put() -> None:
    client = FakeS3()
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    await storage.put("k", b"abc")
    assert len(client.put_calls) == 1
    assert client.part_sizes == []


async def test_a_small_stream_is_one_part_even_below_the_minimum() -> None:
    client = FakeS3()
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    await storage.put("k", _stream([1 * MIB, 1 * MIB]))
    assert client.part_sizes == [2 * MIB]
    assert MIN_PART_BYTES == 5 * MIB


async def test_an_empty_stream_still_makes_one_part() -> None:
    client = FakeS3()
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    await storage.put("k", _stream([]))
    assert client.part_sizes == [0]
    assert client.completed == [{"ETag": "etag-1", "PartNumber": 1}]


async def test_a_failed_part_aborts_the_upload_and_is_transient() -> None:
    client = FakeS3(fail_part=2)
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    with pytest.raises(TransientError):
        await storage.put("k", _stream([6 * MIB, 6 * MIB]))
    assert client.aborted is True
    assert client.completed is None


async def test_a_failed_upload_closes_the_stream_so_the_file_is_released() -> None:
    """The stream reads a file; closing it lets the cleanup delete that file on Windows."""
    client = FakeS3(fail_part=1)
    storage = S3ObjectStorage(client, bucket="b")  # type: ignore[arg-type]
    closed: list[bool] = []

    async def reading() -> AsyncIterator[bytes]:
        try:
            yield b"x" * (6 * MIB)
            yield b"x" * (6 * MIB)
        finally:
            closed.append(True)

    with pytest.raises(TransientError):
        await storage.put("k", reading())
    assert closed == [True]
