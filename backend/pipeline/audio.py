"""FFmpeg helpers. The binary comes from the system if present, else from the imageio-ffmpeg wheel."""

from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np

from utils.errors import AcquisitionError

SR = 16_000


@lru_cache
def ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except RuntimeError as exc:
        raise AcquisitionError("FFmpeg is missing on this server. Install FFmpeg and restart SpeechForge.") from exc


def probe(path: Path) -> dict:
    """Read duration, codec, sample rate and channels from FFmpeg's banner (no ffprobe needed)."""
    out = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace").stderr
    line = next((x for x in out.splitlines() if " Audio: " in x), None)
    if not line:
        raise AcquisitionError("This file has no audio track that can be read. Try MP3, WAV, M4A, FLAC, OGG, WebM or MP4.")
    codec = re.search(r"Audio: (\w+)", line)
    rate = re.search(r"(\d+) Hz", line)
    layout = re.search(r"Hz, ([\w.]+)", line)
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    return {
        "codec": codec.group(1) if codec else "unknown",
        "sample_rate": int(rate.group(1)) if rate else 0,
        "channels": {"mono": 1, "stereo": 2}.get(layout.group(1), 6) if layout else 0,
        "duration": int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3]) if dur else None,
    }


def decode(path: Path, max_seconds: float | None = None) -> np.ndarray:
    """Any media file to 16 kHz mono float32. Nothing is trimmed, so times always match the original."""
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-vn", "-map", "0:a:0"]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    audio = np.frombuffer(r.stdout, np.float32).copy()
    if r.returncode and not len(audio):
        raise AcquisitionError("The audio could not be decoded. The file may be damaged or incomplete.")
    if not np.isfinite(audio).all():
        audio = np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0)
    return audio


def encode(audio: np.ndarray, dst: Path, codec: str) -> None:
    """codec 'flac' keeps every bit for reprocessing; 'aac' is the small file the browser plays."""
    args = {"flac": ["-c:a", "flac", "-sample_fmt", "s16"], "aac": ["-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart"]}[codec]
    r = subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", *args, str(dst)],
                       input=np.clip(audio, -1, 1).astype(np.float32).tobytes(), capture_output=True)
    if r.returncode:
        raise AcquisitionError(f"FFmpeg could not write the audio: {r.stderr.decode(errors='replace')[-200:]}")


def encode_original(src: Path, dst: Path) -> None:
    """Playback copy made from the upload itself, so listeners hear more than 16 kHz when there is more."""
    r = subprocess.run([ffmpeg(), "-v", "error", "-y", "-nostdin", "-i", str(src), "-vn", "-map", "0:a:0", "-ac", "1",
                        "-ar", "44100", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(dst)], capture_output=True)
    if r.returncode:
        raise AcquisitionError("The audio could not be converted for playback.")
