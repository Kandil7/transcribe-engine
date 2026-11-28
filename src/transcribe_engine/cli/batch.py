"""Planning a folder run: which files are media, which are already done, and what the run reports.

Nothing here talks to the server. `main.py` uploads each file it is told to and prints the progress;
this module decides which files those are and summarises the outcome.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from transcribe_engine.cli.outputs import job_folders

__all__ = ["MEDIA_SUFFIXES", "BatchResult", "completed_names", "is_media", "media_files"]

# Audio and video containers the server accepts (domain/media_rules.py).
MEDIA_SUFFIXES = frozenset(
    {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".mp4", ".mov", ".mkv", ".webm"}
)
_IGNORED_PREFIXES = (".", "~$")  # hidden files and Office lock files


def is_media(path: Path) -> bool:
    return (
        path.is_file()
        and path.suffix.lower() in MEDIA_SUFFIXES
        and not path.name.startswith(_IGNORED_PREFIXES)
    )


def media_files(folder: Path, recursive: bool) -> list[Path]:
    """The media files in `folder`, in name order. With `recursive`, subfolders too."""
    candidates = folder.rglob("*") if recursive else folder.glob("*")
    return sorted((path for path in candidates if is_media(path)), key=lambda p: str(p).lower())


def completed_names(root: Path) -> frozenset[str]:
    """Source file names that already have a completed job folder under `root`."""
    return frozenset(
        str(manifest.get("source_file"))
        for manifest, _ in job_folders(root)
        if manifest.get("state") == "COMPLETED"
    )


@dataclass
class BatchResult:
    """What a folder run did: how many files finished, were skipped, or failed (with the reason)."""

    done: int = 0
    skipped: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 1 if self.failures else 0

    def summary(self) -> str:
        return f"{self.done} done, {self.skipped} skipped, {len(self.failures)} failed"
