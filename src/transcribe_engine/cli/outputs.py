"""Where `te` writes its results, and what each file is called.

Layout: one folder per job, so a reader never has to guess which file belongs to which clip.

    out/
      <clip name>--<first 8 characters of the job id>/
        manifest.json          job id, source file name, state, warnings, formats, written time
        transcript.json        the word-level result (the `json` format)
        transcript.txt         plain text (`txt`); canonical, md and csv keep their own names
        subtitles.srt          subtitles (`srt`) for the chosen profile and numerals
        subtitles.vtt          subtitles (`vtt`)
        chapters.json          chapters by rule (`te transcribe --chapters`)

The manifest holds the source's file name, not its folder: a shared transcript should not
reveal where it was stored on the machine.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "CHAPTERS_FILE",
    "MANIFEST_FILE",
    "file_name_for",
    "folder_name_for",
    "manifest_for",
    "read_manifest",
    "safe_stem",
]

MANIFEST_FILE = "manifest.json"
CHAPTERS_FILE = "chapters.json"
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


def manifest_for(  # noqa: PLR0913 - a manifest has many fields; all are keyword-only
    *,
    job_id: str,
    source_name: str,
    state: str,
    warnings: Sequence[str],
    formats: Sequence[str],
    profile: str,
    numerals: str,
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
