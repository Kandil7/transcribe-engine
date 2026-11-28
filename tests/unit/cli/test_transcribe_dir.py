"""`te transcribe-dir` on a mock HTTP transport: a folder of media files, one job per file.

Positive controls: every media file in the folder gets a job and a folder of results, in name
order. Negative controls: other files are never uploaded; a completed file is skipped unless
--force; a failed file does not stop the batch unless --stop-on-error; an unreachable API stops it
at once instead of failing every file.
"""

import hashlib
import io
import json
import re
from pathlib import Path

import httpx
import pytest

from transcribe_engine.cli import main as cli
from transcribe_engine.cli.api import ApiClient

API = "http://api.test"
KEY = "te_test_key"
SRT = "1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n".encode()


class _Backend:
    """A fake server. Each upload is tied to its file name, and a job fails if its file is in
    `failing`."""

    def __init__(self, failing: set[str] | None = None, unreachable: bool = False) -> None:
        self.failing = failing or set()
        self.unreachable = unreachable
        self.uploaded: list[str] = []  # file names, in upload order
        self.created: list[str] = []  # file names that got a job
        self._uploads: dict[str, str] = {}  # upload id -> file name
        self._jobs: dict[str, str] = {}  # job id -> file name
        self._ticket = ""
        self._tickets_issued = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.unreachable:
            raise httpx.ConnectError("connection refused", request=request)
        path = request.url.path
        if request.method == "POST" and path == "/v1/uploads":
            return self._new_ticket()
        if request.method == "POST" and request.url.host == "store.test":
            return self._store(request.content)
        if request.method == "POST" and path == "/v1/transcriptions":
            return self._create(request.content)
        if request.method == "GET" and path.startswith("/v1/transcriptions/"):
            return self._read(path)
        return httpx.Response(404, json={"code": "not_found", "title": "Not found"})

    def _new_ticket(self) -> httpx.Response:
        self._tickets_issued += 1
        self._ticket = f"{self._tickets_issued:032x}"
        ticket = {"upload_id": self._ticket, "url": "http://store.test/up", "fields": {}}
        return httpx.Response(201, json={**ticket, "max_bytes": 10**9})

    def _store(self, content: bytes) -> httpx.Response:
        found = re.search(rb'filename="([^"]+)"', content)
        assert found is not None
        name = found.group(1).decode()
        self._uploads[self._ticket] = name
        self.uploaded.append(name)
        return httpx.Response(204)

    def _create(self, content: bytes) -> httpx.Response:
        name = self._uploads[json.loads(content)["upload_id"]]
        job_id = hashlib.sha256(name.encode()).hexdigest()[:32]
        self._jobs[job_id] = name
        self.created.append(name)
        return httpx.Response(202, json={"id": job_id})

    def _read(self, path: str) -> httpx.Response:
        if path.endswith("/result"):
            return httpx.Response(200, content=b'{"words": []}')
        if path.endswith("/subtitles"):
            return httpx.Response(200, content=SRT)
        job_id = path.rsplit("/", 1)[1]
        state = "FAILED" if self._jobs[job_id] in self.failing else "COMPLETED"
        body = {
            "id": job_id,
            "state": state,
            "stage": None,
            "progress": 100,
            "warnings": [],
            "error_code": None,
        }
        return httpx.Response(200, json=body)


def _use(monkeypatch: pytest.MonkeyPatch, backend: _Backend) -> None:
    transport = httpx.MockTransport(backend.handle)
    real = ApiClient

    def factory(base_url: str, api_key: str | None) -> ApiClient:
        return real(base_url, api_key, transport=transport)

    monkeypatch.setattr(cli, "ApiClient", factory)


def _run(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> tuple[int, str]:
    monkeypatch.setenv("TE_API_KEY", KEY)
    out = io.StringIO()
    code = cli.main(["--api-url", API, "transcribe-dir", *argv, "--formats", "json,srt"], out=out)
    return code, out.getvalue()


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "media"
    folder.mkdir()
    for name in ("b.wav", "a.mp3", "notes.txt", ".hidden.mp3", "~$lock.mp4"):
        (folder / name).write_bytes(b"media")
    return folder


def test_every_media_file_gets_a_job_in_name_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backend = _Backend()
    _use(monkeypatch, backend)
    out = tmp_path / "out"
    code, text = _run([str(_folder(tmp_path)), "--out", str(out)], monkeypatch)
    assert code == 0, text
    # The .txt, the hidden file and the lock file are never sent.
    assert backend.created == ["a.mp3", "b.wav"]
    assert "2 done, 0 skipped, 0 failed" in text
    assert len(list(out.glob("a--*"))) == 1
    assert (out / "INDEX.md").is_file()


def test_subfolders_are_included_only_with_recursive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = _folder(tmp_path)
    (folder / "sub").mkdir()
    (folder / "sub" / "c.mp4").write_bytes(b"video")
    backend = _Backend()
    _use(monkeypatch, backend)
    out = str(tmp_path / "out")
    assert _run([str(folder), "--out", out], monkeypatch)[0] == 0
    assert backend.created == ["a.mp3", "b.wav"]
    assert _run([str(folder), "--out", out, "--recursive"], monkeypatch)[0] == 0
    # The recursive run skips the two files the first run completed, and sends only c.mp4.
    assert backend.created == ["a.mp3", "b.wav", "c.mp4"]


def test_a_rerun_skips_completed_files_unless_forced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backend = _Backend()
    _use(monkeypatch, backend)
    folder = _folder(tmp_path)
    out = str(tmp_path / "out")
    assert _run([str(folder), "--out", out], monkeypatch)[0] == 0
    code, text = _run([str(folder), "--out", out], monkeypatch)
    assert code == 0
    assert "0 done, 2 skipped, 0 failed" in text
    assert backend.created == ["a.mp3", "b.wav"]  # nothing was sent the second time
    code, text = _run([str(folder), "--out", out, "--force"], monkeypatch)
    assert code == 0
    assert "2 done" in text
    assert backend.created == ["a.mp3", "b.wav", "a.mp3", "b.wav"]


def test_a_failed_file_does_not_stop_the_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = _folder(tmp_path)
    (folder / "c.mp3").write_bytes(b"media")
    backend = _Backend(failing={"b.wav"})
    _use(monkeypatch, backend)
    out = tmp_path / "out"
    code, text = _run([str(folder), "--out", str(out)], monkeypatch)
    assert code == 1
    assert "2 done, 0 skipped, 1 failed" in text
    assert "failed: b.wav" in text
    assert backend.created == ["a.mp3", "b.wav", "c.mp3"]  # the batch went on past b.wav
    assert len(list(out.glob("c--*"))) == 1  # the file after the failure was saved


def test_stop_on_error_ends_at_the_first_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    backend = _Backend(failing={"a.mp3"})
    _use(monkeypatch, backend)
    argv = [str(_folder(tmp_path)), "--out", str(tmp_path / "out"), "--stop-on-error"]
    code, text = _run(argv, monkeypatch)
    assert code == 1
    assert backend.created == ["a.mp3"]  # b.wav was never sent
    assert "stopped at the first failure" in text


def test_an_unreachable_api_stops_at_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    backend = _Backend(unreachable=True)
    _use(monkeypatch, backend)
    code, _ = _run([str(_folder(tmp_path)), "--out", str(tmp_path / "out")], monkeypatch)
    assert code == 1
    assert backend.uploaded == []
    assert "API did not answer" in capsys.readouterr().err


def test_a_folder_without_media_or_a_missing_folder_is_one_clear_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _use(monkeypatch, _Backend())
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "notes.txt").write_bytes(b"text")
    assert _run([str(empty)], monkeypatch)[0] == 1
    assert "no audio or video files" in capsys.readouterr().err
    assert _run([str(tmp_path / "missing")], monkeypatch)[0] == 1
    assert "not a folder" in capsys.readouterr().err
