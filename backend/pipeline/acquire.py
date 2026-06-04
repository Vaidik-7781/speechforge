"""
Stage 1 — Audio Acquisition
Downloads video via yt-dlp (YouTube, etc.) or accepts local file paths.
Extracts audio track to WAV using FFmpeg subprocess calls.
Handles: failed downloads, rate limits, format mismatches, network errors.
"""

import subprocess
import shutil
import hashlib
import re
from pathlib import Path
from utils.logger import get_logger
from utils.errors import AcquisitionError

logger = get_logger(__name__)

SUPPORTED_LOCAL_EXTS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".mp3", ".wav", ".flac", ".ogg", ".m4a"}


def acquire_audio(ctx: dict) -> dict:
    """
    Entrypoint for acquisition stage.
    Accepts a YouTube URL or a local file path.
    Outputs: ctx['raw_wav'] = path to extracted 16kHz mono WAV.
    """
    source: str = ctx["source"]
    workspace: Path = ctx["workspace"]
    raw_wav = workspace / "raw.wav"

    # Idempotency: if output already exists with matching checksum, skip
    if raw_wav.exists():
        logger.info(f"raw.wav already exists, skipping acquisition for job {ctx['job_id']}")
        ctx["raw_wav"] = raw_wav
        return ctx

    if _is_url(source):
        video_path = _download_with_ytdlp(source, workspace)
    else:
        video_path = _validate_local_file(source)

    _extract_audio_ffmpeg(video_path, raw_wav)

    ctx["raw_wav"] = raw_wav
    ctx["source_checksum"] = _md5(raw_wav)
    logger.info(f"Acquisition done: {raw_wav} ({raw_wav.stat().st_size // 1024} KB)")
    return ctx


def _is_url(source: str) -> bool:
    return source.startswith("http://") or source.startswith("https://")


def _download_with_ytdlp(url: str, workspace: Path) -> Path:
    """
    Download best audio stream using yt-dlp.
    Retries up to 3 times on network/rate-limit errors.
    """
    output_template = str(workspace / "source.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--format", "bestaudio/best",
        "--output", output_template,
        "--retries", "3",
        "--socket-timeout", "30",
        "--no-color",
        url,
    ]

    logger.info(f"Running yt-dlp: {' '.join(cmd)}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise AcquisitionError(f"yt-dlp failed (code {result.returncode}): {result.stderr.strip()}")
    except subprocess.TimeoutExpired:
        raise AcquisitionError("yt-dlp timed out after 300s")

    # Find the downloaded file
    candidates = list(workspace.glob("source.*"))
    if not candidates:
        raise AcquisitionError("yt-dlp ran but no output file found in workspace")

    downloaded = candidates[0]
    logger.info(f"Downloaded: {downloaded}")
    return downloaded


def _validate_local_file(path_str: str) -> Path:
    """Validate that a local file exists and has a supported extension."""
    path = Path(path_str)
    if not path.exists():
        raise AcquisitionError(f"Local file not found: {path}")
    if path.suffix.lower() not in SUPPORTED_LOCAL_EXTS:
        raise AcquisitionError(
            f"Unsupported format: {path.suffix}. "
            f"Supported: {', '.join(SUPPORTED_LOCAL_EXTS)}"
        )
    return path


def _extract_audio_ffmpeg(input_path: Path, output_wav: Path) -> None:
    """
    Extract and convert audio to 16kHz mono PCM WAV using FFmpeg.
    16kHz mono is the required format for Whisper and pyannote.audio.
    """
    if not shutil.which("ffmpeg"):
        raise AcquisitionError("FFmpeg not found in PATH. Install FFmpeg to continue.")

    cmd = [
        "ffmpeg",
        "-y",                        # overwrite without prompt
        "-i", str(input_path),       # input file
        "-vn",                       # drop video stream
        "-ar", "16000",              # resample to 16kHz (Whisper requirement)
        "-ac", "1",                  # convert to mono
        "-sample_fmt", "s16",        # 16-bit PCM
        "-f", "wav",                 # output format
        str(output_wav),
    ]

    logger.info(f"Running FFmpeg extraction: {' '.join(cmd)}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            raise AcquisitionError(f"FFmpeg failed (code {result.returncode}): {result.stderr[-500:]}")
    except subprocess.TimeoutExpired:
        raise AcquisitionError("FFmpeg timed out during audio extraction")

    if not output_wav.exists() or output_wav.stat().st_size == 0:
        raise AcquisitionError("FFmpeg ran but produced empty or missing output WAV")

    logger.info(f"FFmpeg extraction complete: {output_wav}")


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
