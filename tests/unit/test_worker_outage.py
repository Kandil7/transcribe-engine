"""A database outage does not stop a worker loop; it waits and retries (D-097).

Positive control: after two outage errors the loop reached the database a third time and went on.
Negative control: an ordinary error (a bug) still stops the loop, so a failure is never hidden, and
the warning names only the error type, never its message (the message can name the host).
"""

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from transcribe_engine import worker
from transcribe_engine.domain.errors import TransientError


class _Reconciler:
    """Each call runs the next step: an exception is raised, None returns normally."""

    def __init__(self, steps: list[Exception | None]) -> None:
        self.calls = 0
        self._steps = steps

    async def run_once(self) -> None:
        step = self._steps[self.calls]
        self.calls += 1
        if step is not None:
            raise step


class _EmptyQueue:
    """Claims nothing; with `fail_first`, the first claim raises the translated outage error."""

    def __init__(self, fail_first: bool = False) -> None:
        self._fail_first = fail_first

    async def claim(self, *args: Any) -> None:
        if self._fail_first:
            self._fail_first = False
            raise TransientError("database connection failed")


async def _handler(job: Any) -> None:  # never reached: the queue has no jobs
    raise AssertionError("no job should be claimed")


async def test_a_database_outage_does_not_stop_the_worker(caplog: pytest.LogCaptureFixture) -> None:
    reconciler = _Reconciler(
        [
            OSError("database is down"),
            ConnectionRefusedError("still down"),
            None,
            RuntimeError("bug"),
        ]
    )
    settings = SimpleNamespace(poll_seconds=0.001, lease_seconds=120, heartbeat_seconds=30.0)
    caplog.set_level(logging.WARNING)
    with pytest.raises(RuntimeError, match="bug"):
        await worker.serve(_EmptyQueue(), _handler, reconciler, settings, "cpu")  # type: ignore[arg-type]
    assert reconciler.calls == 4  # the loop ran again after each outage (positive control)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert all("OSError" in w or "ConnectionRefusedError" in w for w in warnings)
    assert "database is down" not in caplog.text  # the message is not logged, only the type


async def test_a_database_error_while_claiming_is_waited_out() -> None:
    """A claim that fails on a database blip (TransientError after translation) is not fatal.

    Positive control: the loop went on after the failed claim and reached the reconciler again.
    """
    reconciler = _Reconciler([None, None, RuntimeError("bug")])
    settings = SimpleNamespace(poll_seconds=0.001, lease_seconds=120, heartbeat_seconds=30.0)
    with pytest.raises(RuntimeError, match="bug"):
        await worker.serve(_EmptyQueue(fail_first=True), _handler, reconciler, settings, "gpu")  # type: ignore[arg-type]
    assert reconciler.calls == 3


async def test_an_ordinary_error_still_stops_the_publisher() -> None:
    class _Publisher:
        calls = 0

        async def run_once(self) -> int:
            self.calls += 1
            raise ValueError("a bug in the publisher")

    publisher = _Publisher()
    settings = SimpleNamespace(poll_seconds=0.001)
    with pytest.raises(ValueError, match="a bug"):
        await worker.serve_publisher(publisher, settings)  # type: ignore[arg-type]
    assert publisher.calls == 1
