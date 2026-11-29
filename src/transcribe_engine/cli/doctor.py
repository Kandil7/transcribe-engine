"""`te doctor`: checks that the local setup can run, and says what to do about each gap.

Each check returns one line with a status: OK, WARN (works, but something is missing) or FAIL (the
next step cannot work). The exit code is 1 only when a FAIL is present. Nothing here changes state.
"""

import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx

__all__ = ["CheckResult", "Status", "run_checks"]

Status = str  # "OK" | "WARN" | "FAIL"
DOCKER_TIMEOUT_S = 20.0
PORT_TIMEOUT_S = 1.0
LOCAL_SERVICES = (("Postgres", 5432), ("MinIO", 9000))
ASR_MODEL_DIR = "models--openai--whisper-large-v3-turbo"
SEARCH_MODEL_DIR = "models--BAAI--bge-m3"
ALIGNER_MODEL_DIR = "models--parseh--aligner-ar"
# The Docker images the compose file uses. Once present, the stack starts with no network.
LOCAL_IMAGES = ("pgvector/pgvector:pg16", "cgr.dev/chainguard/minio:latest")


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


def _hf_hub(env: Mapping[str, str]) -> Path:
    home = env.get("HF_HOME")
    base = Path(home) if home else Path.home() / ".cache" / "huggingface"
    return base / "hub"


def check_python() -> CheckResult:
    version = sys.version_info
    text = f"{version.major}.{version.minor}.{version.micro}"
    if version >= (3, 12):
        return CheckResult("Python", "OK", text)
    return CheckResult("Python", "FAIL", f"{text}; the project needs 3.12 (run: uv sync)")


def check_tool(name: str) -> CheckResult:
    found = shutil.which(name)
    if found:
        return CheckResult(name, "OK", found)
    hint = "install FFmpeg and put it on PATH" if name.startswith("ff") else f"install {name}"
    return CheckResult(name, "FAIL", f"not found; {hint}")


def check_docker(
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> CheckResult:
    if shutil.which("docker") is None:
        return CheckResult(
            "Docker", "FAIL", "not found; Postgres and MinIO run in Docker (make up)"
        )
    try:
        done = run(["docker", "info"], capture_output=True, timeout=DOCKER_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return CheckResult(
            "Docker", "FAIL", "the Docker daemon did not answer; start Docker Desktop"
        )
    if done.returncode == 0:
        return CheckResult("Docker", "OK", "daemon running")
    return CheckResult("Docker", "FAIL", "the Docker daemon is not running; start Docker Desktop")


def check_port(name: str, port: int, host: str = "127.0.0.1") -> CheckResult:
    try:
        with socket.create_connection((host, port), timeout=PORT_TIMEOUT_S):
            return CheckResult(name, "OK", f"{host}:{port} accepts connections")
    except OSError:
        return CheckResult(name, "WARN", f"{host}:{port} is closed; run `te up`")


def check_model_cache(env: Mapping[str, str], directory: str, label: str, need: str) -> CheckResult:
    snapshots = _hf_hub(env) / directory / "snapshots"
    if snapshots.is_dir() and any(snapshots.iterdir()):
        return CheckResult(label, "OK", f"cached under {_hf_hub(env)}")
    return CheckResult(label, "WARN", f"not in the local cache; {need}")


def check_image(
    image: str,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> CheckResult:
    """Whether a Docker image is already on this machine. Pulling needs the network once."""
    try:
        done = run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            timeout=DOCKER_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return CheckResult(image, "WARN", "Docker did not answer; the image cannot be checked")
    if done.returncode == 0:
        return CheckResult(image, "OK", "present locally; no network needed to start it")
    return CheckResult(image, "WARN", "not on this machine; run `docker compose pull` once, online")


def check_api(api_url: str, api_key: str | None, client: httpx.Client | None = None) -> CheckResult:
    http = client or httpx.Client(timeout=5.0)
    try:
        docs = http.get(f"{api_url}/docs")
    except httpx.HTTPError:
        return CheckResult("API", "WARN", f"{api_url} does not answer; run `te dev`")
    finally:
        if client is None:
            http.close()
    if docs.status_code != 200:
        return CheckResult("API", "FAIL", f"{api_url}/docs answered HTTP {docs.status_code}")
    if not api_key:
        return CheckResult("API key", "WARN", "TE_API_KEY is not set; see `te seed`")
    return CheckResult("API", "OK", f"{api_url} answers; the key is set (not checked here)")


def run_checks(
    *,
    api_url: str,
    api_key: str | None,
    env: Mapping[str, str] | None = None,
    checks: list[Callable[[], CheckResult]] | None = None,
) -> list[CheckResult]:
    environment = dict(os.environ if env is None else env)
    if checks is None:
        checks = [
            check_python,
            lambda: check_tool("uv"),
            lambda: check_tool("ffmpeg"),
            lambda: check_tool("ffprobe"),
            check_docker,
            *(lambda n=n, p=p: check_port(n, p) for n, p in LOCAL_SERVICES),
            lambda: check_api(api_url, api_key),
            lambda: check_model_cache(
                environment, ASR_MODEL_DIR, "ASR model", "the local engine needs it (see README)"
            ),
            lambda: check_model_cache(
                environment, SEARCH_MODEL_DIR, "Search model", "search stays off until it is cached"
            ),
            lambda: check_model_cache(
                environment, ALIGNER_MODEL_DIR, "Aligner model", "word times need it (see README)"
            ),
            *(lambda image=image: check_image(image) for image in LOCAL_IMAGES),
        ]
    return [check() for check in checks]
