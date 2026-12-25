"""Stage 1 — Get the audio: an uploaded file, a microphone take, or a link fetched with yt-dlp."""

from __future__ import annotations

import ipaddress
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import config
from pipeline.audio import ffmpeg
from utils.errors import AcquisitionError
from utils.logger import get_logger

logger = get_logger(__name__)

EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wma", ".amr", ".aiff", ".aif",
              ".mp4", ".mkv", ".webm", ".mov", ".avi", ".3gp", ".m4v", ".mpeg", ".mpg"}


def check_link(url: str) -> str:
    """Only public http(s) addresses. A link must not become a way to read the server's own network."""
    url = url.strip()
    parts = urlparse(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise AcquisitionError("Paste a full link that starts with https://")
    if not config.ALLOW_PRIVATE_LINKS:
        try:
            infos = socket.getaddrinfo(parts.hostname, None)
        except socket.gaierror as exc:
            raise AcquisitionError(f"The address {parts.hostname} could not be found.") from exc
        if any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
            raise AcquisitionError("Links to private or local addresses are not allowed.")
    return url


def fetch_link(url: str, folder: Path) -> tuple[Path, str]:
    """Download the best audio stream. Returns the file and the title of the page."""
    check_link(url)
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--format", "bestaudio/best", "--no-progress", "--no-color",
           "--retries", "3", "--socket-timeout", "30", "--max-filesize", f"{config.MAX_UPLOAD_MB}M",
           "--ffmpeg-location", ffmpeg(), "--no-simulate", "--print", "%(title)s", "--output", str(folder / "source.%(ext)s"), "--", url]
    logger.info("Fetching a link with yt-dlp")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
    except subprocess.TimeoutExpired as exc:
        raise AcquisitionError("The download took longer than 20 minutes and was stopped.") from exc
    files = [f for f in folder.glob("source.*") if f.suffix != ".part"]
    if r.returncode or not files:
        err = next((x for x in reversed(r.stderr.splitlines()) if x.startswith("ERROR")), "").removeprefix("ERROR:").strip()
        raise AcquisitionError(f"The link could not be downloaded. {err[:240] or 'The file may be larger than the limit.'}")
    title = next((x.strip() for x in r.stdout.splitlines() if x.strip()), "")
    return files[0], title[:180]
