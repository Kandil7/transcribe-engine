"""Downloading the audio of a link (a video, or a whole playlist) into a folder with yt-dlp.

The download is audio only, converted to MP3 with FFmpeg, so the folder can go straight to
`te transcribe-dir`. This module does not check that you have the right to download the link: that
is your responsibility, and the README says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import yt_dlp
from yt_dlp.utils import DownloadError

from transcribe_engine.cli.api import CliError

if TYPE_CHECKING:  # the options type is declared in the type stubs only
    from yt_dlp.YoutubeDL import _Params

__all__ = ["download_options", "fetch_audio"]

# yt-dlp's output template: the title (cut to 120 bytes, so long Arabic titles stay within file name
# limits) and the video id, which keeps two videos with the same title apart.
_NAME_TEMPLATE = "%(title).120B [%(id)s].%(ext)s"


def download_options(folder: Path, *, playlist: bool) -> _Params:
    """The yt-dlp options for an audio-only download into `folder`. Pure: it touches no network."""
    return {
        "format": "bestaudio/best",
        "outtmpl": str(folder / _NAME_TEMPLATE),
        "noplaylist": not playlist,
        "restrictfilenames": False,
        "quiet": True,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "128"}
        ],
    }


def fetch_audio(url: str, folder: Path, *, playlist: bool) -> None:
    """Download the audio of `url` (and of every entry, for a playlist) into `folder`.

    Raises CliError when the link cannot be downloaded."""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with yt_dlp.YoutubeDL(download_options(folder, playlist=playlist)) as downloader:
            downloader.download([url])
    except DownloadError as error:
        raise CliError(f"could not download {url}: {error}") from error
