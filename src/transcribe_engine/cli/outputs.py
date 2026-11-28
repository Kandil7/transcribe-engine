"""Where `te` writes its results, what each file is called, and how a reader checks them.

Layout: one folder per job, so a reader never has to guess which file belongs to which clip.

    out/
      INDEX.md                 every job, newest first (see `te transcribe`, `te outputs`)
      <clip name>--<first 8 characters of the job id>/
        manifest.json          job id, source file name, state, warnings, formats, written time,
                               and a SHA-256 and size for every file in the folder
        transcript.json        the word-level result (the `json` format)
        transcript.txt         plain text (`txt`); canonical, md and csv keep their own names
        subtitles.srt          subtitles (`srt`) for the chosen profile and numerals
        subtitles.vtt          subtitles (`vtt`)
        chapters.json          chapters by rule (`te transcribe --chapters`)

The manifest holds the source's file name, not its folder: a shared transcript should not reveal
where it was stored on the machine. Checksums let `te outputs --verify` show a file that changed
or went missing after it was written.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "CHAPTERS_FILE",
    "INDEX_FILE",
    "MANIFEST_FILE",
    "digest",
    "file_name_for",
    "folder_name_for",
    "index_markdown",
    "job_folders",
    "manifest_for",
    "read_manifest",
    "safe_stem",
    "verify_folder",
]

MANIFEST_FILE = "manifest.json"
CHAPTERS_FILE = "chapters.json"
INDEX_FILE = "INDEX.md"
RESULT_FILE_NAMES: Mapping[str, str] = {
    "json": "transcript.json",
    "canonical": "transcript.canonical.json",
    "txt": "transcript.txt",
    "md": "transcript.md",
    "csv": "transcript.csv",
}
SUBTITLE_FILE_NAMES: Mapping[str, str] = {"srt": "subtitles.srt", "vtt": "subtitles.vtt"}
MAX_STEM_CHARS = 60
JOB_PREFIX_CHARS = 8
_UNSAFE = re.compile(r"[^\w\-]+")
_READ_BLOCK = 1 << 20


def safe_stem(source_name: str) -> str:
    """A file-name-safe version of the clip's name. Arabic letters are kept (word characters)."""
    stem = Path(source_name).stem
    cleaned = _UNSAFE.sub("_", stem).strip("_")[:MAX_STEM_CHARS].strip("_")
    return cleaned or "clip"


def folder_name_for(source_name: str, job_id: str) -> str:
    return f"{safe_stem(source_name)}--{job_id[:JOB_PREFIX_CHARS]}"


def file_name_for(fmt: str) -> str:
    """The file name for one requested format. Raises for a format the CLI does not know."""
    if fmt in RESULT_FILE_NAMES:
        return RESULT_FILE_NAMES[fmt]
    if fmt in SUBTITLE_FILE_NAMES:
        return SUBTITLE_FILE_NAMES[fmt]
    raise ValueError(f"no file name for format {fmt!r}")


def digest(path: Path) -> str:
    """SHA-256 of a file, read in blocks so a long transcript never sits in memory whole."""
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_READ_BLOCK), b""):
            sha.update(block)
    return sha.hexdigest()


def file_records(folder: Path, names: Sequence[str]) -> dict[str, dict[str, Any]]:
    """The checksum and size of each named file in a job folder, for the manifest."""
    records: dict[str, dict[str, Any]] = {}
    for name in names:
        path = folder / name
        records[name] = {"sha256": digest(path), "bytes": path.stat().st_size}
    return records


def manifest_for(  # noqa: PLR0913 - a manifest has many fields; all are keyword-only
    *,
    job_id: str,
    source_name: str,
    state: str,
    warnings: Sequence[str],
    formats: Sequence[str],
    profile: str,
    numerals: str,
    files: Mapping[str, Mapping[str, Any]] | None = None,
    written_at: datetime | None = None,
) -> dict[str, Any]:
    moment = written_at or datetime.now(UTC)
    return {
        "job_id": job_id,
        "source_file": Path(source_name).name,
        "state": state,
        "warnings": list(warnings),
        "formats": list(formats),
        "subtitle_profile": profile,
        "numerals": numerals,
        "written_at": moment.isoformat(timespec="seconds"),
        "files": {name: dict(record) for name, record in (files or {}).items()},
    }


def read_manifest(folder: Path) -> dict[str, Any] | None:
    """The manifest of a job folder, or None when it has none (a stray folder, or a broken file)."""
    path = folder / MANIFEST_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def job_folders(root: Path) -> list[tuple[dict[str, Any], Path]]:
    """Every job folder under `root` that has a manifest, newest first. Folders named with an
    underscore (such as _legacy) are not jobs and are skipped."""
    jobs: list[tuple[dict[str, Any], Path]] = []
    if not root.is_dir():
        return jobs
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name.startswith("_"):
            continue
        manifest = read_manifest(folder)
        if manifest is not None:
            jobs.append((manifest, folder))
    jobs.sort(key=lambda item: str(item[0].get("written_at", "")), reverse=True)
    return jobs


def verify_folder(folder: Path, manifest: Mapping[str, Any]) -> list[str]:
    """Problems in one job folder: a file that is missing, or whose content no longer matches the
    checksum in its manifest. Empty when every recorded file is intact. A manifest written before
    checksums existed has none to check, and that is reported as a note, not as a problem."""
    recorded = manifest.get("files")
    if not isinstance(recorded, dict) or not recorded:
        return ["no checksums recorded (written before checksums were added)"]
    problems: list[str] = []
    for name, record in recorded.items():
        path = folder / name
        if not path.is_file():
            problems.append(f"missing {name}")
        elif not isinstance(record, dict) or digest(path) != record.get("sha256"):
            problems.append(f"changed {name}")
    return problems


def index_markdown(jobs: Sequence[tuple[dict[str, Any], Path]]) -> str:
    """The job list as Markdown. A source name's pipe characters are escaped so the table holds."""
    lines = [
        "# Transcriptions",
        "",
        "Written by `te`; do not edit. Newest first. Each manifest.json holds the checksums.",
        "",
        "| Written | State | Clip | Formats | Folder |",
        "| --- | --- | --- | --- | --- |",
    ]
    for manifest, folder in jobs:
        written = str(manifest.get("written_at", "?"))
        state = str(manifest.get("state", "?"))
        clip = str(manifest.get("source_file", "?")).replace("|", "\\|")
        formats = ", ".join(str(f) for f in manifest.get("formats", []))
        lines.append(
            f"| {written} | {state} | {clip} | {formats} | [{folder.name}]({folder.name}/) |"
        )
    if not jobs:
        lines.append("| | | no jobs yet | | |")
    return "\n".join(lines) + "\n"
