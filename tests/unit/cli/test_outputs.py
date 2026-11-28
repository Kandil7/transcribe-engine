"""Output layout: `te` writes one folder per job. Also the `te outputs` listing.

Positive controls: a clip name becomes a readable folder name with the job's short id, and the
listing shows the job it wrote. Negative controls: unsafe characters are cleaned, a folder without a
manifest is not listed, and the manifest never holds a folder path.
"""

import io
import json
from datetime import datetime
from pathlib import Path

import pytest

from transcribe_engine.cli import main as cli
from transcribe_engine.cli.outputs import (
    digest,
    file_name_for,
    file_records,
    folder_name_for,
    index_markdown,
    job_folders,
    manifest_for,
    read_manifest,
    safe_stem,
    verify_folder,
)

JOB = "0123456789abcdef0123456789abcdef"


def test_a_clip_name_keeps_arabic_and_drops_unsafe_characters() -> None:
    assert (
        safe_stem("001_288446_Moqadimet Ibn Khaldoun (1).mp3")
        == "001_288446_Moqadimet_Ibn_Khaldoun_1"
    )
    assert safe_stem("مقدمة ابن خلدون.mp3") == "مقدمة_ابن_خلدون"


def test_an_empty_or_symbol_only_name_becomes_clip() -> None:
    assert safe_stem("!!!.mp3") == "clip"


def test_the_folder_carries_the_clip_and_the_short_job_id() -> None:
    assert folder_name_for("chapter8_001.mp3", JOB) == "chapter8_001--01234567"


def test_each_format_has_a_fixed_file_name() -> None:
    assert file_name_for("json") == "transcript.json"
    assert file_name_for("srt") == "subtitles.srt"
    assert file_name_for("vtt") == "subtitles.vtt"
    with pytest.raises(ValueError, match="pdf"):
        file_name_for("pdf")


def test_the_manifest_holds_the_source_name_not_a_folder_path() -> None:
    manifest = manifest_for(
        job_id=JOB,
        source_name="D:/private/clip.mp3",
        state="COMPLETED",
        warnings=[],
        formats=["json"],
        profile="broadcast",
        numerals="western",
    )
    assert manifest["source_file"] == "clip.mp3"
    assert "private" not in json.dumps(manifest)


def test_a_folder_without_a_manifest_is_not_a_job(tmp_path: Path) -> None:
    (tmp_path / "stray").mkdir()
    assert read_manifest(tmp_path / "stray") is None


def _write_job(root: Path, source: str, written: str, state: str = "COMPLETED") -> Path:
    folder = root / folder_name_for(source, JOB[:8] + written[-4:].ljust(24, "0"))
    folder.mkdir(parents=True)
    manifest = manifest_for(
        job_id=JOB[:8] + written[-4:].ljust(24, "0"),
        source_name=source,
        state=state,
        warnings=[],
        formats=["json", "srt"],
        profile="broadcast",
        numerals="western",
        written_at=datetime.fromisoformat(written),
    )
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def test_outputs_lists_job_folders_newest_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_job(tmp_path, "old.mp3", "2026-11-26T10:00:00+00:00")
    _write_job(tmp_path, "new.mp3", "2026-11-28T10:00:00+00:00")
    (tmp_path / "loose.json").write_text("{}", encoding="utf-8")
    out = io.StringIO()
    code = cli.main(["outputs", "--dir", str(tmp_path)], out=out)
    text = out.getvalue()
    assert code == 0
    assert text.index("new.mp3") < text.index("old.mp3")
    assert "loose file(s)" in text


def test_outputs_says_so_when_there_is_nothing(tmp_path: Path) -> None:
    out = io.StringIO()
    cli.main(["outputs", "--dir", str(tmp_path)], out=out)
    assert "no job folders" in out.getvalue()


def _job_with_files(root: Path, files: dict[str, bytes]) -> Path:
    folder = root / "clip--01234567"
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    manifest = manifest_for(
        job_id=JOB,
        source_name="clip.mp3",
        state="COMPLETED",
        warnings=[],
        formats=["json"],
        profile="broadcast",
        numerals="western",
        files=file_records(folder, list(files)),
    )
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def test_the_digest_is_the_sha256_of_the_bytes(tmp_path: Path) -> None:
    path = tmp_path / "f.txt"
    path.write_bytes(b"abc")
    assert digest(path) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_an_intact_folder_verifies(tmp_path: Path) -> None:
    folder = _job_with_files(tmp_path, {"transcript.json": b"{}"})
    assert verify_folder(folder, read_manifest(folder) or {}) == []


def test_a_changed_file_is_reported(tmp_path: Path) -> None:
    folder = _job_with_files(tmp_path, {"transcript.json": b"{}"})
    (folder / "transcript.json").write_bytes(b"[]")
    assert verify_folder(folder, read_manifest(folder) or {}) == ["changed transcript.json"]


def test_a_missing_file_is_reported(tmp_path: Path) -> None:
    folder = _job_with_files(tmp_path, {"subtitles.srt": b"1"})
    (folder / "subtitles.srt").unlink()
    assert verify_folder(folder, read_manifest(folder) or {}) == ["missing subtitles.srt"]


def test_an_old_manifest_is_a_note_not_a_problem(tmp_path: Path) -> None:
    folder = _write_job(tmp_path, "old.mp3", "2026-11-26T10:00:00+00:00")
    manifest = read_manifest(folder) or {}
    assert verify_folder(folder, manifest) == [
        "no checksums recorded (written before checksums were added)"
    ]


def test_the_index_lists_newest_first_and_escapes_pipes(tmp_path: Path) -> None:
    _write_job(tmp_path, "old.mp3", "2026-11-26T10:00:00+00:00")
    _write_job(tmp_path, "a|b.mp3", "2026-11-28T10:00:00+00:00")
    text = index_markdown(job_folders(tmp_path))
    assert text.index(r"a\|b.mp3") < text.index("old.mp3")
    assert "](" in text


def test_verify_exits_one_on_a_change_and_zero_when_intact(tmp_path: Path) -> None:
    folder = _job_with_files(tmp_path, {"transcript.json": b"{}"})
    assert cli.main(["outputs", "--dir", str(tmp_path), "--verify"], out=io.StringIO()) == 0
    (folder / "transcript.json").write_bytes(b"[]")
    assert cli.main(["outputs", "--dir", str(tmp_path), "--verify"], out=io.StringIO()) == 1
