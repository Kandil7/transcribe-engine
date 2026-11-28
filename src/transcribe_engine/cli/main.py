"""`te`: the command line for running this project locally.

    te doctor                       check the setup and say what to fix
    te up | te down                 start or stop Postgres and MinIO (Docker)
    te migrate | te seed            apply migrations; create the local tenant and key (once)
    te dev                          run the API and the cpu and gpu workers (Ctrl-C stops)
    te transcribe FILE              upload, wait, and save the formats you ask for
    te status|wait|cancel|delete JOB
    te result JOB [--format json]   json, canonical, txt, md or csv
    te subtitles JOB                srt or vtt, with a profile and numerals
    te chapters JOB                 chapters by rule: json or youtube lines
    te search QUERY                 search the indexed transcripts
    te index JOB | te chunks JOB    index a job for search; list its indexed chunks

The API key is read from TE_API_KEY (the key `te seed` prints once). The API is TE_API_URL, default
http://127.0.0.1:8000. Exit code 0 on success, 1 on any failure, with one line on stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO

import httpx

from transcribe_engine.cli.api import ApiClient, CliError
from transcribe_engine.cli.batch import BatchResult, completed_names, media_files
from transcribe_engine.cli.doctor import CheckResult, run_checks
from transcribe_engine.cli.fetch import fetch_audio
from transcribe_engine.cli.outputs import (
    CHAPTERS_FILE,
    INDEX_FILE,
    MANIFEST_FILE,
    file_name_for,
    file_records,
    folder_name_for,
    index_markdown,
    job_folders,
    manifest_for,
    verify_folder,
)

__all__ = ["main", "run"]

DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_FORMATS = "json,txt,srt,vtt"
RESULT_FORMATS = frozenset({"json", "canonical", "txt", "md", "csv"})
SUBTITLE_FORMATS = frozenset({"srt", "vtt"})
PROFILES = ("broadcast", "youtube", "social_vertical")
NUMERALS = ("western", "arabic_indic")
REPO_ROOT = Path(__file__).resolve().parents[3]

Out = TextIO
Confirm = Callable[[str], str]
Handler = Callable[[argparse.Namespace, Out, Confirm], int]


def _api_key() -> str:
    key = os.environ.get("TE_API_KEY", "").strip()
    if not key:
        raise CliError("TE_API_KEY is not set. Run `te seed` once and export the key it prints.")
    return key


def _client(args: argparse.Namespace) -> ApiClient:
    return ApiClient(args.api_url, _api_key())


def _write(out: Out, text: str) -> None:
    out.write(text if text.endswith("\n") else text + "\n")


def _save(data: bytes, path: Path, out: Out) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    _write(out, f"saved {path}")


def _emit(data: bytes, output: str | None, out: Out) -> None:
    if output:
        _save(data, Path(output), out)
    else:
        _write(out, data.decode("utf-8", errors="replace"))


def _clock(seconds: float) -> str:
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


# --- local stack ---------------------------------------------------------------------------------


def _repo_command(argv: list[str], out: Out) -> int:
    """Run a fixed command from the repository root (compose, migrations and scripts live there)."""
    if not (REPO_ROOT / "pyproject.toml").is_file():
        raise CliError(f"this command runs from a repository checkout; not found at {REPO_ROOT}")
    out.flush()
    # The argument lists are built in this module from fixed strings, never from user text.
    return subprocess.call(argv, cwd=REPO_ROOT)  # noqa: S603


LOCAL_COMMANDS: dict[str, list[str]] = {
    "up": ["docker", "compose", "up", "-d", "--wait"],
    "down": ["docker", "compose", "down"],
    "migrate": [sys.executable, "-m", "alembic", "upgrade", "head"],
    "seed": [sys.executable, "scripts/seed.py"],
    "dev": [sys.executable, "scripts/dev.py"],
}


def _local(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    return _repo_command(LOCAL_COMMANDS[args.command], out)


def _doctor(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    api_key = os.environ.get("TE_API_KEY", "").strip() or None
    results: list[CheckResult] = run_checks(api_url=args.api_url, api_key=api_key)
    width = max(len(r.name) for r in results)
    for result in results:
        _write(out, f"{result.status:<4} {result.name:<{width}}  {result.detail}")
    return 1 if any(r.status == "FAIL" for r in results) else 0


# --- transcribe a file ---------------------------------------------------------------------------


def _check_formats(text: str) -> None:
    unknown = [f for f in _parse_formats(text) if f not in RESULT_FORMATS | SUBTITLE_FORMATS]
    if unknown:
        raise CliError(f"unknown format(s): {', '.join(unknown)}")


def _transcribe(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    _check_formats(args.formats)
    with _client(args) as client:
        _transcribe_file(client, Path(args.file), args, out, wait=not args.no_wait)
    return 0


def _transcribe_file(
    client: ApiClient, path: Path, args: argparse.Namespace, out: Out, *, wait: bool
) -> None:
    """Upload one file, then (if `wait`) wait for its job and save the formats.

    Raises CliError when the job fails."""
    upload_id = client.upload(path)
    _write(out, f"uploaded {path.name}")
    job_id = client.create_job(
        upload_id,
        language=args.language,
        engine=args.engine,
        diarization=args.diarization,
        speakers=args.speakers,
    )
    _write(out, f"job {job_id} created")
    if not wait:
        _write(out, job_id)
        return
    job = client.wait(job_id, on_state=_progress_printer(out), timeout_s=args.timeout)
    if job["state"] != "COMPLETED":
        warnings = ", ".join(job.get("warnings") or []) or "none"
        raise CliError(
            f"job {job_id} ended {job['state']} (error {job.get('error_code') or '-'}; "
            f"warnings {warnings})"
        )
    for warning in job.get("warnings") or []:
        _write(out, f"warning: {warning}")
    _save_formats(client, job_id, path.name, list(job.get("warnings") or []), args, out)


def _transcribe_dir(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    _check_formats(args.formats)
    folder = Path(args.folder)
    if not folder.is_dir():
        raise CliError(f"not a folder: {folder}")
    files = media_files(folder, args.recursive)
    if not files:
        raise CliError(f"no audio or video files in {folder}")
    already_done = frozenset() if args.force else completed_names(Path(args.out))
    result = BatchResult()
    with _client(args) as client:
        for number, path in enumerate(files, 1):
            label = f"[{number}/{len(files)}] {path.name}"
            if path.name in already_done:
                result.skipped += 1
                _write(out, f"{label}: already completed, skipped (use --force to redo)")
                continue
            _write(out, label)
            try:
                _transcribe_file(client, path, args, out, wait=True)
            except httpx.TransportError:
                raise  # the API is not reachable: every later file would fail the same way
            except (CliError, httpx.HTTPError) as error:
                result.failures.append(f"{path.name}: {error}")
                _write(out, f"  failed: {error}")
                if args.stop_on_error:
                    _write(out, "stopped at the first failure (--stop-on-error)")
                    break
                continue
            result.done += 1
    _write(out, result.summary())
    for line in result.failures:
        _write(out, f"  failed: {line}")
    return result.exit_code


def _fetch(args: argparse.Namespace, out: Out, confirm: Confirm) -> int:
    """Download a link's audio into a folder; with --transcribe, then transcribe that folder."""
    if args.transcribe:
        _check_formats(args.formats)
    folder = Path(args.to)
    fetch_audio(args.url, folder, playlist=not args.single)
    _write(out, f"audio saved in {folder.resolve()}")
    if not args.transcribe:
        _write(out, f"next: te transcribe-dir {folder}")
        return 0
    batch_args = argparse.Namespace(
        **vars(args), folder=str(folder), recursive=False, force=False, stop_on_error=False
    )
    return _transcribe_dir(batch_args, out, confirm)


def _parse_formats(text: str) -> list[str]:
    return [f.strip().lower() for f in text.split(",") if f.strip()]


def _progress_printer(out: Out) -> Callable[[dict[str, Any]], None]:
    last: list[Any] = []

    def report(job: dict[str, Any]) -> None:
        key = [job["state"], job.get("progress")]
        if key != last:
            last[:] = key
            _write(out, f"state {job['state']} progress {job.get('progress', 0)}")

    return report


def _save_formats(
    client: ApiClient,
    job_id: str,
    source_name: str,
    warnings: list[str],
    args: argparse.Namespace,
    out: Out,
) -> None:
    formats = _parse_formats(args.formats)
    root = Path(args.out)
    folder = root / folder_name_for(source_name, job_id)
    written: list[str] = []
    for fmt in formats:
        if fmt in SUBTITLE_FORMATS:
            params = {"format": fmt, "profile": args.profile, "numerals": args.numerals}
            data = client.get_bytes(f"/v1/transcriptions/{job_id}/subtitles", params)
        else:
            data = client.get_bytes(f"/v1/transcriptions/{job_id}/result", {"format": fmt})
        _save(data, folder / file_name_for(fmt), out)
        written.append(file_name_for(fmt))
    if args.chapters:
        data = client.get_bytes(f"/v1/transcriptions/{job_id}/chapters", {"format": "json"})
        _save(data, folder / CHAPTERS_FILE, out)
        written.append(CHAPTERS_FILE)
    manifest = manifest_for(
        job_id=job_id,
        source_name=source_name,
        state="COMPLETED",
        warnings=warnings,
        formats=formats + (["chapters"] if args.chapters else []),
        profile=args.profile,
        numerals=args.numerals,
        files=file_records(folder, written),
    )
    body = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    _save(body, folder / MANIFEST_FILE, out)
    _write(out, f"outputs in {folder.resolve()}")
    _write_index(root, out)


def _write_index(root: Path, out: Out) -> None:
    """Rewrite INDEX.md from the job folders' manifests, so the folder reads as one list."""
    _save(index_markdown(job_folders(root)).encode("utf-8"), root / INDEX_FILE, out)


# --- jobs ----------------------------------------------------------------------------------------


def _status(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    with _client(args) as client:
        job = client.job(args.job)
    _write(out, json.dumps(job, ensure_ascii=False, indent=2))
    return 0


def _wait(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    with _client(args) as client:
        job = client.wait(args.job, timeout_s=args.timeout)
    _write(out, str(job["state"]))
    return 0 if job["state"] == "COMPLETED" else 1


def _action(name: str, success: str) -> Handler:
    """A command that only calls one job route (cancel, index) and reports the result."""

    def run_action(args: argparse.Namespace, out: Out, _: Confirm) -> int:
        with _client(args) as client:
            getattr(client, name)(args.job)
        _write(out, success.format(job=args.job))
        return 0

    return run_action


def _delete(args: argparse.Namespace, out: Out, confirm: Confirm) -> int:
    if not args.yes and confirm(f"Delete all data of job {args.job}? Type yes: ").strip() != "yes":
        _write(out, "not deleted")
        return 1
    with _client(args) as client:
        client.delete(args.job)
    _write(out, f"deletion of job {args.job} requested")
    return 0


# --- read results --------------------------------------------------------------------------------


def _result(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    if args.format not in RESULT_FORMATS:
        raise CliError(f"--format must be one of {', '.join(sorted(RESULT_FORMATS))}")
    with _client(args) as client:
        data = client.get_bytes(f"/v1/transcriptions/{args.job}/result", {"format": args.format})
    _emit(data, args.output, out)
    return 0


def _subtitles(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    if args.format not in SUBTITLE_FORMATS:
        raise CliError("--format must be srt or vtt")
    if args.profile not in PROFILES:
        raise CliError(f"--profile must be one of {', '.join(PROFILES)}")
    params = {"format": args.format, "profile": args.profile, "numerals": args.numerals}
    with _client(args) as client:
        data = client.get_bytes(f"/v1/transcriptions/{args.job}/subtitles", params)
    _emit(data, args.output, out)
    return 0


def _chapters(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    if args.format not in ("json", "youtube"):
        raise CliError("--format must be json or youtube")
    with _client(args) as client:
        data = client.get_bytes(f"/v1/transcriptions/{args.job}/chapters", {"format": args.format})
    _emit(data, args.output, out)
    return 0


# --- search --------------------------------------------------------------------------------------


def _outputs(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    root = Path(args.dir)
    if not root.is_dir():
        _write(out, f"no outputs yet: {root.resolve()} does not exist")
        return 0
    jobs = job_folders(root)
    if args.index:
        _write_index(root, out)
    if args.verify:
        return _verify(jobs, out)
    for manifest, folder in jobs:
        state = manifest.get("state", "?")
        _write(
            out, f"{manifest.get('written_at', '')}  {state:<9}  {manifest.get('source_file', '?')}"
        )
        formats = ", ".join(manifest.get("formats", []))
        _write(out, f"    {folder.name}  ({formats})")
    if not jobs:
        _write(out, f"no job folders in {root.resolve()}")
    loose = [p.name for p in root.iterdir() if p.is_file() and p.name != INDEX_FILE]
    if loose:
        _write(out, f"{len(loose)} loose file(s) at the top level (older runs; see _legacy/)")
    return 0


def _verify(jobs: list[tuple[dict[str, Any], Path]], out: Out) -> int:
    """Check every job folder against its checksums. Any problem makes the exit code 1."""
    problems = 0
    for manifest, folder in jobs:
        found = verify_folder(folder, manifest)
        if not found:
            _write(out, f"OK       {folder.name}")
        elif all(item.startswith("no checksums") for item in found):
            _write(out, f"NOTE     {folder.name}: {found[0]}")
        else:
            problems += 1
            _write(out, f"PROBLEM  {folder.name}: {'; '.join(found)}")
    _write(out, f"{len(jobs)} job(s) checked, {problems} with problems")
    return 1 if problems else 0


def _search(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    with _client(args) as client:
        hits = client.search(args.query, limit=args.limit)
    if args.json:
        _write(out, json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        _write(out, "no hits")
        return 0
    for hit in hits:
        _write(out, f"{hit['job_id']}  {_clock(int(hit['start_ms']) // 1000)}  {hit['body']}")
        _write(out, f"    {hit['deeplink']}")
    return 0


def _chunks(args: argparse.Namespace, out: Out, _: Confirm) -> int:
    with _client(args) as client:
        body = json.loads(client.get_bytes(f"/v1/transcriptions/{args.job}/rag-chunks"))
    for chunk in body["chunks"]:
        _write(out, f"{_clock(int(chunk['start_ms']) // 1000)}  {chunk['body']}")
    _write(out, f"{len(body['chunks'])} chunks")
    return 0


# --- parser --------------------------------------------------------------------------------------


def _add_local(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    sub.add_parser("up", help="start Postgres and MinIO (Docker)")
    sub.add_parser("down", help="stop Postgres and MinIO")
    sub.add_parser("migrate", help="apply database migrations")
    sub.add_parser("seed", help="create the local tenant and API key (prints the key once)")
    sub.add_parser("dev", help="run the API and the cpu and gpu workers (Ctrl-C stops)")
    sub.add_parser("doctor", help="check the local setup and say what to fix")


def _add_job_options(p: argparse.ArgumentParser) -> None:
    """The options every transcription command takes, defined once for both commands."""
    p.add_argument("--language", default="ar", help="language code (default: ar)")
    p.add_argument("--engine", help="ASR engine, if you want to pin one")
    p.add_argument("--diarization", action="store_true", help="label speakers")
    p.add_argument("--speakers", type=int, help="number of speakers, 1 to 10")
    p.add_argument("--formats", default=DEFAULT_FORMATS, help="json,canonical,txt,md,csv,srt,vtt")
    p.add_argument("--profile", default="broadcast", choices=PROFILES, help="subtitle profile")
    p.add_argument("--numerals", default="western", choices=NUMERALS)
    p.add_argument("--chapters", action="store_true", help="also save the chapters as JSON")
    p.add_argument("--out", default="out", help="output folder (default: out)")
    p.add_argument("--timeout", type=float, default=3600.0, help="seconds to wait per file")


def _add_transcribe(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    t = sub.add_parser("transcribe", help="upload a file, wait for it, and save the formats")
    t.add_argument("file", help="an audio or video file")
    _add_job_options(t)
    t.add_argument("--no-wait", action="store_true", help="print the job id and return")


def _add_transcribe_dir(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    b = sub.add_parser(
        "transcribe-dir", help="transcribe every audio or video file in a folder, one at a time"
    )
    b.add_argument("folder", help="a folder of audio or video files")
    b.add_argument("--recursive", action="store_true", help="include subfolders")
    b.add_argument(
        "--force", action="store_true", help="transcribe files that already have a completed job"
    )
    b.add_argument(
        "--stop-on-error",
        action="store_true",
        help="stop at the first failed file (default: go on)",
    )
    _add_job_options(b)


def _add_fetch(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    f = sub.add_parser("fetch", help="download the audio of a link or playlist with yt-dlp")
    f.add_argument("url", help="a video or playlist link")
    f.add_argument("--to", default="downloads", help="folder for the audio (default: downloads)")
    f.add_argument("--single", action="store_true", help="only the video, not its playlist")
    f.add_argument("--transcribe", action="store_true", help="transcribe the files afterwards")
    _add_job_options(f)


def _add_jobs(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    sub.add_parser("status", help="print a job as JSON").add_argument("job")
    w = sub.add_parser("wait", help="wait until a job is terminal")
    w.add_argument("job")
    w.add_argument("--timeout", type=float, default=3600.0)
    sub.add_parser("cancel", help="cancel a queued or running job").add_argument("job")
    d = sub.add_parser("delete", help="request deletion of a job's data")
    d.add_argument("job")
    d.add_argument("--yes", action="store_true", help="do not ask for confirmation")


def _add_reads(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    r = sub.add_parser("result", help="print or save a transcript")
    r.add_argument("job")
    r.add_argument("--format", default="json", help="json, canonical, txt, md or csv")
    r.add_argument("-o", "--output", help="write to this file instead of stdout")
    sb = sub.add_parser("subtitles", help="print or save subtitles")
    sb.add_argument("job")
    sb.add_argument("--format", default="srt", help="srt or vtt")
    sb.add_argument("--profile", default="broadcast", choices=PROFILES)
    sb.add_argument("--numerals", default="western", choices=NUMERALS)
    sb.add_argument("-o", "--output")
    ch = sub.add_parser("chapters", help="print or save the chapters")
    ch.add_argument("job")
    ch.add_argument("--format", default="json", help="json or youtube")
    ch.add_argument("-o", "--output")


def _add_search(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    se = sub.add_parser("search", help="search the indexed transcripts")
    se.add_argument("query")
    se.add_argument("--limit", type=int, default=10, help="at most 50 (default: 10)")
    se.add_argument("--json", action="store_true", help="print the hits as JSON")
    sub.add_parser("index", help="index a job's latest version for search").add_argument("job")
    sub.add_parser("chunks", help="list a job's indexed chunks").add_argument("job")
    o = sub.add_parser("outputs", help="list the job folders in the output folder")
    o.add_argument("--dir", default="out", help="the output folder (default: out)")
    o.add_argument("--verify", action="store_true", help="check every file against its checksum")
    o.add_argument("--index", action="store_true", help="rewrite out/INDEX.md")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="te", description="Run the Transcribe Engine locally: transcribe, read and search."
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("TE_API_URL", DEFAULT_API_URL),
        help="the API base URL (default: TE_API_URL or %(default)s)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _add_local(sub)
    _add_transcribe(sub)
    _add_transcribe_dir(sub)
    _add_fetch(sub)
    _add_jobs(sub)
    _add_reads(sub)
    _add_search(sub)
    return parser


HANDLERS: dict[str, Handler] = {
    **dict.fromkeys(LOCAL_COMMANDS, _local),
    "doctor": _doctor,
    "transcribe": _transcribe,
    "transcribe-dir": _transcribe_dir,
    "fetch": _fetch,
    "status": _status,
    "wait": _wait,
    "cancel": _action("cancel", "cancel requested for {job}"),
    "delete": _delete,
    "result": _result,
    "subtitles": _subtitles,
    "chapters": _chapters,
    "search": _search,
    "index": _action("index", "{job} indexed for search"),
    "chunks": _chunks,
    "outputs": _outputs,
}


def _utf8_output(stream: TextIO) -> None:
    """Arabic titles must print everywhere.

    On Windows a redirected stdout uses the legacy code page, which cannot encode them, and a long
    folder run then stops at its first title. A stream that cannot be reconfigured (a test's
    StringIO) is left alone."""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="replace")


def main(
    argv: Sequence[str] | None = None,
    *,
    out: Out | None = None,
    confirm: Confirm = input,
) -> int:
    stream = out if out is not None else sys.stdout
    _utf8_output(stream)
    _utf8_output(sys.stderr)
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        return HANDLERS[args.command](args, stream, confirm)
    except CliError as error:
        sys.stderr.write(f"te: {error}\n")
        return 1
    except httpx.HTTPError as error:
        sys.stderr.write(
            f"te: the API did not answer ({type(error).__name__}); start it with `te dev`\n"
        )
        return 1
    except KeyboardInterrupt:
        sys.stderr.write("te: stopped\n")
        return 130


def run() -> None:
    """The `te` console script."""
    raise SystemExit(main())
