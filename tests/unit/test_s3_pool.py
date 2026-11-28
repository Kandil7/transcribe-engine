"""The S3 client's connection pool holds every chunk read at once.

Chunk reads run up to TE_ASR_CONCURRENCY at once (32 by default). With botocore's default pool
of 10, the extra reads were discarded and reconnected, and the log filled with "Connection pool
is full".

Positive control: the pool is at least the default concurrency. Negative control: a pool smaller
than that default is what the test would catch.
"""

from types import SimpleNamespace

from transcribe_engine import main

DEFAULT_CHUNK_CONCURRENCY = 32


def test_the_s3_pool_holds_the_default_number_of_chunk_reads() -> None:
    settings = SimpleNamespace(
        s3_endpoint_url="http://127.0.0.1:9000",
        s3_access_key="access",
        s3_secret_key="secret",  # noqa: S106 - a placeholder; the client never connects here
        s3_region="us-east-1",
        s3_bucket="bucket",
    )
    storage = main.build_storage(settings)
    pool = storage._client.meta.config.max_pool_connections  # type: ignore[attr-defined]
    assert pool == main.S3_POOL_CONNECTIONS
    assert pool >= DEFAULT_CHUNK_CONCURRENCY
