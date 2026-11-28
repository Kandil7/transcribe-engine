"""The Silero adapter on a file longer than one window. The whole-file load ran out of memory on an
81-minute clip, so this checks the window reader. It needs the ml extra (torch, silero-vad).

Positive control: the sample count is exact across several windows, so every window was read at the
right offset. Negative control: a silent file has no speech region, so nothing is invented at the
window edges.
"""

import importlib
import io
import wave
from pathlib import Path

import numpy as np
import pytest

from tests.fakes.storage import FakeObjectStorage
from transcribe_engine.domain.vad import VadParams

pytestmark = [pytest.mark.contract]

RATE = 16_000


def _silent_wav(seconds: float) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(np.zeros(int(seconds * RATE), dtype="<i2").tobytes())
    return buffer.getvalue()


async def test_windows_read_every_sample_and_find_no_speech_in_silence(tmp_path: Path) -> None:
    pytest.importorskip("silero_vad")
    pytest.importorskip("torch")
    module = importlib.import_module("transcribe_engine.infrastructure.ml.silero_vad")
    storage = FakeObjectStorage()
    seconds = 7.5
    await storage.put("work/t/j/audio.wav", _silent_wav(seconds))
    detector = module.SileroVad(storage, tmp_path, window_seconds=2, overlap_seconds=1)
    result = await detector.analyze("work/t/j/audio.wav", VadParams.from_mapping({}))
    assert result.total_samples == int(seconds * RATE)
    assert result.regions == ()
