"""Every model loader reads from the local cache only (offline operation).

The stack must run with no network. A loader that calls Hugging Face without local_files_only checks
the network even when the model is cached, so it fails or waits on an offline machine. The Hugging
Face call is replaced by a stub that records its arguments; no network is used.

Positive control: a missing model is a PermanentError, not a download. Negative control: the stub
would have been asked for a download if local_files_only were not passed.
"""

import huggingface_hub
import pytest

from tests.fakes.storage import FakeObjectStorage
from transcribe_engine.domain.errors import PermanentError
from transcribe_engine.infrastructure.alignment.load import load_wav2vec2_aligner


def test_the_aligner_loads_from_the_local_cache_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_snapshot(
        model_id: str, revision: str | None = None, local_files_only: bool = False
    ) -> str:
        seen["local_files_only"] = local_files_only
        raise OSError("not in the local cache")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot)
    with pytest.raises(PermanentError):
        load_wav2vec2_aligner(FakeObjectStorage(), "parseh/aligner-ar", "rev")  # type: ignore[arg-type]
    assert seen == {"local_files_only": True}
