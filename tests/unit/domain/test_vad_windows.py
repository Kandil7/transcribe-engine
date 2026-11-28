"""VAD windows and region merging for long files (pure domain, no model).

Positive controls: windows cover the whole file, each one overlaps the previous by the overlap, and
regions that overlap or touch are joined. Negative controls: separated regions stay separate, and a
file shorter than one window is a single window (no window is invented).
"""

import pytest

from transcribe_engine.domain.chunks import SpeechRegion
from transcribe_engine.domain.vad import detection_windows, union_regions


def test_windows_cover_the_whole_file_with_the_overlap() -> None:
    windows = detection_windows(total_samples=100, window=40, overlap=10)
    assert [(w.start_sample, w.end_sample) for w in windows] == [(0, 40), (30, 70), (60, 100)]
    assert [w.overlap_with_prev for w in windows] == [0, 10, 10]


def test_the_last_window_ends_exactly_at_the_end_of_the_file() -> None:
    windows = detection_windows(total_samples=95, window=40, overlap=10)
    assert windows[-1].end_sample == 95
    assert windows[0].start_sample == 0


def test_a_file_shorter_than_one_window_is_one_window() -> None:
    windows = detection_windows(total_samples=30, window=40, overlap=10)
    assert [(w.start_sample, w.end_sample) for w in windows] == [(0, 30)]


def test_an_empty_file_has_no_windows() -> None:
    assert detection_windows(total_samples=0, window=40, overlap=10) == ()


def test_a_window_must_be_longer_than_the_overlap() -> None:
    with pytest.raises(ValueError, match="longer than the overlap"):
        detection_windows(total_samples=100, window=10, overlap=10)


def test_overlapping_and_touching_regions_are_joined() -> None:
    merged = union_regions(
        [SpeechRegion(0, 40, 0.9), SpeechRegion(35, 60, 0.7), SpeechRegion(60, 80, 0.8)]
    )
    assert [(r.start_sample, r.end_sample) for r in merged] == [(0, 80)]
    assert merged[0].prob == 0.9


def test_separated_regions_stay_separate_and_sorted() -> None:
    merged = union_regions([SpeechRegion(200, 300), SpeechRegion(0, 100), SpeechRegion(150, 160)])
    assert [(r.start_sample, r.end_sample) for r in merged] == [(0, 100), (150, 160), (200, 300)]


def test_no_regions_stay_no_regions() -> None:
    assert union_regions([]) == ()
