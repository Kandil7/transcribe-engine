"""`te fetch`: download a link's audio with yt-dlp, without any network.

yt-dlp is replaced by a fake downloader that records the options and writes a file, so the tests
check what the command asks for and what it does with the result, not what YouTube returns.

Positive controls: the audio is saved into the folder; --transcribe hands the folder on. Negative
controls: a download error is one clear message with exit 1; --single asks for the video only.
"""

import io
from pathlib import Path
from typing import Any

import pytest
from yt_dlp.utils import DownloadError

from transcribe_engine.cli import fetch
from transcribe_engine.cli import main as cli

URL = "https://example.test/watch?v=abc"


class _Recorder:
    """What the fake downloader was asked to do, across one test."""

    def __init__(self) -> None:
        self.params: list[dict[str, Any]] = []
        self.urls: list[list[str]] = []
        self.fail_with: Exception | None = None


def _fake_downloader(recorder: _Recorder) -> type:
    class FakeYoutubeDL:
        def __init__(self, params: dict[str, Any]) -> None:
            recorder.params.append(dict(params))
            self._params = params

        def __enter__(self) -> "FakeYoutubeDL":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def download(self, urls: list[str]) -> int:
            recorder.urls.append(list(urls))
            if recorder.fail_with is not None:
                raise recorder.fail_with
            folder = Path(self._params["outtmpl"]).parent
            (folder / "lecture [abc].mp3").write_bytes(b"audio")
            return 0

    return FakeYoutubeDL


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    rec = _Recorder()
    monkeypatch.setattr(fetch.yt_dlp, "YoutubeDL", _fake_downloader(rec))
    return rec


def _run(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(["fetch", *argv], out=out)
    return code, out.getvalue()


def test_the_options_ask_for_audio_only_as_mp3(tmp_path: Path) -> None:
    options = fetch.download_options(tmp_path, playlist=True)
    assert options["format"] == "bestaudio/best"
    assert options["postprocessors"][0]["key"] == "FFmpegExtractAudio"
    assert options["postprocessors"][0]["preferredcodec"] == "mp3"
    assert options["outtmpl"].startswith(str(tmp_path))
    assert "%(id)s" in options["outtmpl"]  # the id keeps two videos with one title apart


def test_a_playlist_is_downloaded_unless_single_is_given(
    recorder: _Recorder, tmp_path: Path
) -> None:
    folder = tmp_path / "dl"
    fetch.fetch_audio(URL, folder, playlist=True)
    fetch.fetch_audio(URL, folder, playlist=False)
    assert [p["noplaylist"] for p in recorder.params] == [False, True]
    assert recorder.urls == [[URL], [URL]]
    assert any(folder.glob("*.mp3"))  # the audio was saved (positive control)


def test_fetch_saves_the_audio_and_says_what_to_run_next(
    recorder: _Recorder, tmp_path: Path
) -> None:
    folder = tmp_path / "dl"
    code, text = _run([URL, "--to", str(folder)])
    assert code == 0, text
    assert "audio saved in" in text
    assert "next: te transcribe-dir" in text
    assert (folder / "lecture [abc].mp3").is_file()


def test_a_download_error_is_one_clear_message_and_exit_one(
    recorder: _Recorder, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    recorder.fail_with = DownloadError("Private video")
    code, _ = _run([URL, "--to", str(tmp_path / "dl")])
    assert code == 1
    err = capsys.readouterr().err
    assert "could not download" in err
    assert "Private video" in err


def test_transcribe_hands_the_folder_on_to_the_batch_run(
    recorder: _Recorder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def fake_batch(args: Any, out: Any, confirm: Any) -> int:
        seen.append(args.folder)
        return 0

    monkeypatch.setattr(cli, "_transcribe_dir", fake_batch)
    folder = tmp_path / "dl"
    code, _ = _run([URL, "--to", str(folder), "--transcribe"])
    assert code == 0
    assert seen == [str(folder)]


def test_single_asks_yt_dlp_for_the_video_only(recorder: _Recorder, tmp_path: Path) -> None:
    code, _ = _run([URL, "--to", str(tmp_path / "dl"), "--single"])
    assert code == 0
    assert recorder.params[0]["noplaylist"] is True
