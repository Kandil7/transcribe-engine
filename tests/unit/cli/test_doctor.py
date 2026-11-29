"""`te doctor` checks: each one says OK, WARN or FAIL, and names the next step.

Positive controls: a cached model directory is OK, a present API with a key is OK. Negative
controls: a missing cache is WARN, a closed port is WARN, an API error is FAIL.
"""

import subprocess
from pathlib import Path

import httpx

from transcribe_engine.cli import doctor


def test_a_cached_model_is_ok(tmp_path: Path) -> None:
    snapshot = tmp_path / "hub" / "models--BAAI--bge-m3" / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    result = doctor.check_model_cache(
        {"HF_HOME": str(tmp_path)}, doctor.SEARCH_MODEL_DIR, "Search model", "x"
    )
    assert result.status == "OK"


def test_a_missing_model_is_a_warning_with_the_next_step(tmp_path: Path) -> None:
    result = doctor.check_model_cache(
        {"HF_HOME": str(tmp_path)}, doctor.SEARCH_MODEL_DIR, "Search model", "search stays off"
    )
    assert result.status == "WARN"
    assert "search stays off" in result.detail


def test_a_closed_port_is_a_warning_that_names_te_up() -> None:
    result = doctor.check_port("Postgres", 1)
    assert result.status == "WARN"
    assert "te up" in result.detail


def test_an_api_that_answers_with_a_key_is_ok() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="docs"))
    client = httpx.Client(transport=transport)
    result = doctor.check_api("http://api.test", "te_key", client=client)
    assert result.status == "OK"


def test_an_api_without_a_key_is_a_warning() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="docs"))
    result = doctor.check_api("http://api.test", None, client=httpx.Client(transport=transport))
    assert result.status == "WARN"
    assert "TE_API_KEY" in result.detail


def test_an_api_error_on_the_docs_page_is_a_failure() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(500))
    result = doctor.check_api("http://api.test", "k", client=httpx.Client(transport=transport))
    assert result.status == "FAIL"


def test_an_unreachable_api_is_a_warning_not_a_crash() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = doctor.check_api(
        "http://api.test", "k", client=httpx.Client(transport=httpx.MockTransport(refuse))
    )
    assert result.status == "WARN"
    assert "te dev" in result.detail


def test_python_version_is_checked() -> None:
    assert doctor.check_python().status in {"OK", "FAIL"}


def test_run_checks_uses_the_given_list_only() -> None:
    fixed = [lambda: doctor.CheckResult("one", "OK", "fine")]
    results = doctor.run_checks(api_url="http://x", api_key=None, checks=fixed)
    assert [r.name for r in results] == ["one"]


def test_an_image_on_the_machine_is_ok_and_a_missing_one_says_pull_once() -> None:
    present = doctor.check_image(
        "pgvector/pgvector:pg16", run=lambda *a, **k: subprocess.CompletedProcess(a, 0)
    )
    assert present.status == "OK"
    missing = doctor.check_image(
        "pgvector/pgvector:pg16", run=lambda *a, **k: subprocess.CompletedProcess(a, 1)
    )
    assert missing.status == "WARN"
    assert "docker compose pull" in missing.detail
