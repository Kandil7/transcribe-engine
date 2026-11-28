"""Run the local stack (S10, `make dev`): compose services, migrations, the bucket, the API and the
cpu and gpu workers. Each process's output is prefixed by its name. Ctrl-C stops everything.

Workers run as local processes so they can use this machine's FFmpeg and, later, its GPU. Postgres
and MinIO run in docker-compose.

A process that exits is restarted after a short wait, so one crash (or a database outage) does not
stop the others. A process that crashes five times in a row stops the stack, so a real bug is not
hidden behind endless restarts (D-097). A process that ran for ten minutes gets its count back.
"""

import subprocess
import sys
import threading
import time
from typing import IO

import boto3
from botocore.exceptions import ClientError

from transcribe_engine.infrastructure.settings import Settings

API_PORT = 8000
MAX_RESTARTS = 5
HEALTHY_SECONDS = 600.0
RESTART_DELAY_S = 5.0


def _ensure_bucket(settings: Settings) -> None:
    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
    )
    try:
        client.create_bucket(Bucket=settings.s3_bucket)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in (
            "BucketAlreadyOwnedByYou",
            "BucketAlreadyExists",
        ):
            raise


def _pump(name: str, stream: IO[str]) -> None:
    for line in stream:
        sys.stdout.write(f"[{name}] {line}")
        sys.stdout.flush()


def _start(name: str, args: list[str]) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if process.stdout is not None:
        threading.Thread(target=_pump, args=(name, process.stdout), daemon=True).start()
    return process


def _specs() -> dict[str, list[str]]:
    return {
        "api": [
            sys.executable,
            "-m",
            "uvicorn",
            "transcribe_engine.api_server:create",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(API_PORT),
            # The access log would write search queries (user words from transcripts) into
            # the log sink. Search queries are not logged (S18, D-087).
            "--no-access-log",
        ],
        "cpu": [sys.executable, "-m", "transcribe_engine.worker", "cpu"],
        "gpu": [sys.executable, "-m", "transcribe_engine.worker", "gpu"],
    }


def main() -> int:
    subprocess.run(["docker", "compose", "up", "-d", "--wait"], check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    settings = Settings()
    _ensure_bucket(settings)
    specs = _specs()
    processes = {name: _start(name, args) for name, args in specs.items()}
    started = dict.fromkeys(specs, time.monotonic())
    restarts = dict.fromkeys(specs, 0)
    sys.stdout.write(f"stack up: API on http://127.0.0.1:{API_PORT}; Ctrl-C to stop\n")
    try:
        while True:
            for name in specs:
                code = processes[name].poll()
                if code is None:
                    continue
                if time.monotonic() - started[name] >= HEALTHY_SECONDS:
                    restarts[name] = 0
                if restarts[name] >= MAX_RESTARTS:
                    sys.stdout.write(
                        f"[dev] {name} exited with code {code} {MAX_RESTARTS} times in a row; "
                        "stopping the stack\n"
                    )
                    return 1
                restarts[name] += 1
                sys.stdout.write(
                    f"[dev] {name} exited with code {code}; restart {restarts[name]} of "
                    f"{MAX_RESTARTS} in {RESTART_DELAY_S:.0f} s\n"
                )
                threading.Event().wait(RESTART_DELAY_S)
                processes[name] = _start(name, specs[name])
                started[name] = time.monotonic()
            threading.Event().wait(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
