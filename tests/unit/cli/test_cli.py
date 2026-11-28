"""`te` command line on a mock HTTP transport: no server, no network, no sleeping.

Each command has a positive control (the expected line or file is produced) and the failure paths
that matter to a user: no key, a refused request, a failed job, an unknown format, a declined
delete.
"""

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from transcribe_engine.cli import main as cli
from transcribe_engine.cli.api import ApiClient, CliError, _describe

API = "http://api.test"
KEY = "te_test_key"
JOB = "0123456789abcdef0123456789abcdef"
_DELETED = {"id": JOB, "deletion_requested_at": "2026-11-28T00:00:00Z"}
UPLOAD = "fedcba9876543210fedcba9876543210"


def _install(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    """Route every ApiClient in the command line to a mock transport built from `handler`."""
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(recording)
    real = ApiClient

    def factory(base_url: str, api_key: str | None) -> ApiClient:
        return real(base_url, api_key, transport=transport)

    monkeypatch.setattr(cli, "ApiClient", factory)
    return seen


def _run(
    argv: list[str], monkeypatch: pytest.MonkeyPatch, key: str | None = KEY
) -> tuple[int, str]:
    if key is None:
        monkeypatch.delenv("TE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TE_API_KEY", key)
    out = io.StringIO()
    code = cli.main(["--api-url", API, *argv], out=out)
    return code, out.getvalue()


def _job_body(state: str, **extra: Any) -> dict[str, Any]:
    body = {
        "id": JOB,
        "state": state,
        "stage": None,
        "progress": 100,
        "warnings": [],
        "error_code": None,
    }
    body.update(extra)
    return body


def test_search_prints_hits_with_a_deep_link(monkeypatch: pytest.MonkeyPatch) -> None:
    hit = {
        "job_id": JOB,
        "start_ms": 5_250,
        "body": "كرة سحرية",
        "deeplink": "/media/m1?t=5",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/search"
        assert request.url.params["q"] == "كرة"
        return httpx.Response(200, json={"hits": [hit]})

    _install(monkeypatch, handler)
    code, text = _run(["search", "كرة"], monkeypatch)
    assert code == 0
    assert f"{JOB}  00:05  كرة سحرية" in text
    assert "/media/m1?t=5" in text


def test_search_without_hits_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, lambda _: httpx.Response(200, json={"hits": []}))
    code, text = _run(["search", "zzz"], monkeypatch)
    assert (code, text.strip()) == (0, "no hits")


def test_no_key_is_one_line_and_exit_one(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    _install(monkeypatch, lambda _: httpx.Response(200, json={"hits": []}))
    code, _ = _run(["search", "x"], monkeypatch, key=None)
    assert code == 1
    assert "TE_API_KEY is not set" in capsys.readouterr().err


def test_a_refused_request_shows_the_problem_code(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    problem = {"type": "x", "title": "Job not found", "status": 404, "code": "job_not_found"}
    _install(monkeypatch, lambda _: httpx.Response(404, json=problem))
    code, _ = _run(["status", JOB], monkeypatch)
    assert code == 1
    assert "HTTP 404 job_not_found: Job not found" in capsys.readouterr().err


def test_describe_falls_back_to_the_status_for_a_plain_body() -> None:
    assert _describe(httpx.Response(502, text="bad gateway")) == "HTTP 502"


def test_transcribe_uploads_waits_and_saves_the_formats(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    audio = tmp_path / "clip.mp3"
    audio.write_bytes(b"ID3-test")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - a mock route table
        path = request.url.path
        calls.append(f"{request.method} {path}")
        if request.method == "POST" and path == "/v1/uploads":
            ticket = {"upload_id": UPLOAD, "url": "http://store.test/up", "fields": {"k": "v"}}
            return httpx.Response(201, json={**ticket, "max_bytes": 10})
        if request.method == "POST" and request.url.host == "store.test":
            return httpx.Response(204)
        if request.method == "POST" and path == "/v1/transcriptions":
            body = json.loads(request.content)
            assert body == {"upload_id": UPLOAD, "language": "ar", "diarization": False}
            return httpx.Response(202, json={"id": JOB})
        if path == f"/v1/transcriptions/{JOB}" and request.method == "GET":
            return httpx.Response(200, json=_job_body("COMPLETED"))
        if path.endswith("/result"):
            return httpx.Response(200, content=b'{"words": []}')
        if path.endswith("/subtitles"):
            return httpx.Response(200, content="1\n00:00:00,000 --> 00:00:01,000\nمرحبا\n".encode())
        return httpx.Response(404, json={"code": "not_found", "title": "Not found"})

    _install(monkeypatch, handler)
    out_dir = tmp_path / "out"
    code, text = _run(
        ["transcribe", str(audio), "--formats", "json,srt", "--out", str(out_dir)], monkeypatch
    )
    assert code == 0, text
    folder = out_dir / f"clip--{JOB[:8]}"
    assert (folder / "transcript.json").read_text(encoding="utf-8") == '{"words": []}'
    assert "مرحبا" in (folder / "subtitles.srt").read_text(encoding="utf-8")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_id"] == JOB
    assert manifest["source_file"] == "clip.mp3"
    assert manifest["state"] == "COMPLETED"
    assert manifest["formats"] == ["json", "srt"]
    expected = hashlib.sha256(b'{"words": []}').hexdigest()
    assert manifest["files"]["transcript.json"]["sha256"] == expected
    assert "clip.mp3" in (out_dir / "INDEX.md").read_text(encoding="utf-8")
    assert f"job {JOB} created" in text
    assert "state COMPLETED" in text


def test_a_failed_job_is_reported_with_its_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    audio = tmp_path / "bad.mp3"
    audio.write_bytes(b"x")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/uploads":
            ticket = {"upload_id": UPLOAD, "url": "http://store.test/u", "fields": {}}
            return httpx.Response(201, json={**ticket, "max_bytes": 1})
        if request.url.host == "store.test":
            return httpx.Response(204)
        if request.method == "POST":
            return httpx.Response(202, json={"id": JOB})
        failed = _job_body("FAILED", error_code="INVALID_MEDIA", warnings=["chunk_failed:1"])
        return httpx.Response(200, json=failed)

    _install(monkeypatch, handler)
    code, _ = _run(["transcribe", str(audio), "--out", str(tmp_path / "o")], monkeypatch)
    assert code == 1
    err = capsys.readouterr().err
    assert "ended FAILED" in err
    assert "INVALID_MEDIA" in err
    assert "chunk_failed:1" in err


def test_an_unknown_format_is_refused_before_any_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    seen = _install(monkeypatch, lambda _: httpx.Response(500))
    code, _ = _run(["transcribe", str(audio), "--formats", "pdf"], monkeypatch)
    assert code == 1
    assert seen == []
    assert "unknown format" in capsys.readouterr().err


def test_delete_asks_first_and_does_nothing_on_no(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, lambda _: httpx.Response(202, json=_DELETED))
    out = io.StringIO()
    monkeypatch.setenv("TE_API_KEY", KEY)
    code = cli.main(["--api-url", API, "delete", JOB], out=out, confirm=lambda _: "no")
    assert code == 1
    assert seen == []
    assert "not deleted" in out.getvalue()


def test_delete_with_yes_requests_deletion(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, lambda _: httpx.Response(202, json=_DELETED))
    code, text = _run(["delete", JOB, "--yes"], monkeypatch)
    assert code == 0
    assert [r.method for r in seen] == ["DELETE"]
    assert "deletion of job" in text


def test_subtitles_pass_profile_and_numerals(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["profile"] == "youtube"
        assert request.url.params["numerals"] == "arabic_indic"
        assert request.url.params["format"] == "vtt"
        return httpx.Response(200, content=b"WEBVTT\n")

    _install(monkeypatch, handler)
    code, text = _run(
        ["subtitles", JOB, "--format", "vtt", "--profile", "youtube", "--numerals", "arabic_indic"],
        monkeypatch,
    )
    assert code == 0
    assert "WEBVTT" in text


def test_chapters_youtube_format_is_passed_through(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = "00:00 مقدمة\n01:00 فصل\n02:00 ختام\n"
    _install(monkeypatch, lambda _: httpx.Response(200, content=lines.encode("utf-8")))
    code, text = _run(["chapters", JOB, "--format", "youtube"], monkeypatch)
    assert code == 0
    assert text.splitlines()[0] == "00:00 مقدمة"


def test_wait_times_out_with_a_clear_error(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    processing = httpx.MockTransport(lambda _: httpx.Response(200, json=_job_body("PROCESSING")))
    client = ApiClient(API, KEY, transport=processing)
    ticks = iter([0.0, 100.0, 200.0])
    with pytest.raises(CliError, match="did not finish"):
        client.wait(JOB, timeout_s=50.0, sleep=lambda _: None, clock=lambda: next(ticks))
    client.close()


def test_unknown_command_is_an_argparse_error(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    with pytest.raises(SystemExit):
        cli.main(["nonsense"], out=io.StringIO())


def test_an_unreachable_api_is_one_line_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _install(monkeypatch, refuse)
    code, _ = _run(["search", "x"], monkeypatch)
    assert code == 1
    err = capsys.readouterr().err
    assert "the API did not answer" in err
    assert "te dev" in err
    assert "Traceback" not in err
