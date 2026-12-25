"""
Stage 2 — Clean and level the audio.

Three versions come out of here, because each consumer wants something different. Measured on
the bundled test meeting with noise added at 5 dB:

  - diarization hears the levelled original. Noise reduction makes voices sound alike; feeding it
    denoised audio merged two of the three speakers (0% error became 28%).
  - Whisper hears the levelled original too, except in heavy noise, where a half-and-half blend
    with the denoised version cut word errors from 18.3% to 14.8%.
  - people hear the denoised version whenever they switch on "Reduce noise" in the player.

Silence is never trimmed from the start: that would shift every timestamp.
"""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from engine.enhance import Denoiser, estimate_snr
from utils.errors import PreprocessingError

SR = 16_000
NOISY_DB = 12.0
TARGET_RMS_DB = -22.0
_HIGHPASS = butter(4, 60, "highpass", fs=SR, output="sos")


@dataclass
class Prepared:
    speakers: np.ndarray      # for diarization and voiceprints
    asr: np.ndarray           # for Whisper
    clean: np.ndarray         # for listening
    snr_db: float
    level_db: float
    blended: bool


def level(audio: np.ndarray) -> np.ndarray:
    """Bring the speech, not the silence around it, to a standard loudness without clipping."""
    if len(audio) > SR:
        frames = librosa.feature.rms(y=audio, frame_length=1024, hop_length=512)[0]
        loud = float(np.sqrt(np.mean(frames[frames >= np.percentile(frames, 60)] ** 2)))
    else:
        loud = float(np.sqrt(np.mean(audio ** 2)))
    if loud < 1e-7:
        return audio
    gain = 10 ** (TARGET_RMS_DB / 20) / loud
    peak = float(np.percentile(np.abs(audio), 99.99)) * gain
    if peak > 0.97:
        gain *= 0.97 / peak
    return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)


def prepare(audio: np.ndarray, denoiser: Denoiser, noise_reduction: str = "auto", progress=None) -> Prepared:
    if len(audio) < SR:
        raise PreprocessingError("The recording is shorter than one second.")
    if float(np.abs(audio).max()) < 1e-4:
        raise PreprocessingError("The recording is silent. Check that the right microphone was used.")
    audio = audio - float(audio.mean())
    filtered = sosfiltfilt(_HIGHPASS, audio).astype(np.float32)
    snr = estimate_snr(filtered)
    speech = level(filtered)
    clean = level(denoiser(speech, progress))
    blend = noise_reduction == "on" or (noise_reduction == "auto" and snr < NOISY_DB)
    asr = level(0.5 * speech + 0.5 * clean) if blend else speech
    rms = 20 * np.log10(float(np.sqrt(np.mean(audio ** 2))) + 1e-9)
    return Prepared(speech, asr, clean, round(snr, 1), round(rms, 1), blend)


def waveform(audio: np.ndarray, bins: int = 1600) -> list[int]:
    """Peak envelope for the player, 0 to 100."""
    bins = min(bins, max(1, len(audio) // 160))
    edges = np.linspace(0, len(audio), bins + 1).astype(int)[:-1]
    peak = np.maximum.reduceat(np.abs(audio), edges)
    top = float(np.percentile(peak, 99)) or 1.0
    return np.clip(peak / top * 100, 0, 100).round().astype(int).tolist()
