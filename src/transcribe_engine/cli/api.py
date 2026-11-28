"""HTTP client for the local API, used by the `te` command line (repo tooling, not a service).

It talks only to the public routes in docs/openapi.json. It reads no secret from a file: the key is
passed in by the caller, from the TE_API_KEY environment variable (as in scripts/demo.py).
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

__all__ = ["TERMINAL_STATES", "ApiClient", "CliError"]

TERMINAL_STATES = frozenset({"COMPLETED", "FAILED", "CANCELLED"})
UPLOAD_TIMEOUT_S = 600.0


class CliError(Exception):
    """A failure to show the user as one line: a refused request, a missing key, a failed job."""


def _describe(response: httpx.Response) -> str:
    """One line from an RFC 9457 problem body, or the status when the body is not one."""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(body, dict):
        code = body.get("code")
        title = body.get("title")
        if code or title:
            return f"HTTP {response.status_code} {code or ''}: {title or ''}".rstrip(": ").strip()
    return f"HTTP {response.status_code}"


class ApiClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(
            base_url=base_url, headers=headers, timeout=timeout, transport=transport
        )
        self._upload = httpx.Client(timeout=UPLOAD_TIMEOUT_S, transport=transport)

    def close(self) -> None:
        self._http.close()
        self._upload.close()

    def __enter__(self) -> "ApiClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _ok(self, response: httpx.Response) -> httpx.Response:
        if response.status_code >= 400:
            raise CliError(_describe(response))
        return response

    def upload(self, path: Path) -> str:
        """Ask for an upload ticket, post the file to it, and return the upload id."""
        if not path.is_file():
            raise CliError(f"no such file: {path}")
        ticket = self._ok(self._http.post("/v1/uploads")).json()
        with path.open("rb") as handle:
            sent = self._upload.post(
                ticket["url"],
                data=ticket["fields"],
                files={"file": (path.name, handle)},
            )
        if sent.status_code >= 400:
            raise CliError(f"the upload was refused: HTTP {sent.status_code}")
        return str(ticket["upload_id"])

    def create_job(
        self,
        upload_id: str,
        *,
        language: str = "ar",
        engine: str | None = None,
        diarization: bool = False,
        speakers: int | None = None,
    ) -> str:
        body: dict[str, Any] = {
            "upload_id": upload_id,
            "language": language,
            "diarization": diarization,
        }
        if engine is not None:
            body["engine"] = engine
        if speakers is not None:
            body["speakers"] = speakers
        return str(self._ok(self._http.post("/v1/transcriptions", json=body)).json()["id"])

    def job(self, job_id: str) -> dict[str, Any]:
        return dict(self._ok(self._http.get(f"/v1/transcriptions/{job_id}")).json())

    def wait(
        self,
        job_id: str,
        *,
        on_state: Callable[[dict[str, Any]], None] | None = None,
        interval_s: float = 2.0,
        timeout_s: float = 900.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> dict[str, Any]:
        """Poll the job until it is terminal. Returns the last job body; a timeout is a CliError."""
        deadline = clock() + timeout_s
        while True:
            job = self.job(job_id)
            if on_state is not None:
                on_state(job)
            if job["state"] in TERMINAL_STATES:
                return job
            if clock() >= deadline:
                raise CliError(f"job {job_id} did not finish within {timeout_s:.0f} s")
            sleep(interval_s)

    def get_bytes(self, path: str, params: dict[str, str] | None = None) -> bytes:
        return self._ok(self._http.get(path, params=params)).content

    def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        response = self._ok(self._http.get("/v1/search", params={"q": query, "limit": str(limit)}))
        return list(response.json()["hits"])

    def index(self, job_id: str) -> dict[str, Any]:
        return dict(self._ok(self._http.post(f"/v1/transcriptions/{job_id}:index")).json())

    def cancel(self, job_id: str) -> dict[str, Any]:
        return dict(self._ok(self._http.post(f"/v1/transcriptions/{job_id}:cancel")).json())

    def delete(self, job_id: str) -> dict[str, Any]:
        return dict(self._ok(self._http.delete(f"/v1/transcriptions/{job_id}")).json())
