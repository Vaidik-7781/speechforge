"""
Stage 2 — Audio Preprocessing
Validates and normalizes the raw WAV produced by Stage 1.
Uses librosa, soundfile, and torchaudio.

Operations:
- Inspect audio metadata: sample rate, channels, duration, format
- Resample to 16kHz if not already (librosa)
- Convert stereo → mono by averaging channels
- Peak-normalize amplitude to [-1, 1]
- Trim leading/trailing silence (librosa)
- Save processed WAV with soundfile
"""

import numpy as np
import librosa
import soundfile as sf
import torchaudio
import torchaudio.transforms as T
import torch
from pathlib import Path
from utils.logger import get_logger
from utils.errors import PreprocessingError

logger = get_logger(__name__)

TARGET_SR = 16_000   # Whisper + pyannote both require 16kHz
TARGET_CHANNELS = 1  # mono


def preprocess_audio(ctx: dict) -> dict:
    """
    Load raw WAV, validate, normalize, and save as processed.wav.
    Populates ctx with audio metadata for downstream stages.
    """
    raw_wav: Path = ctx["raw_wav"]
    workspace: Path = ctx["workspace"]
    processed_wav = workspace / "processed.wav"

    # --- Inspect with soundfile (fast, no decoding) ---
    info = sf.info(str(raw_wav))
    logger.info(
        f"Raw audio: {info.duration:.1f}s | {info.samplerate}Hz | "
        f"{info.channels}ch | {info.format} / {info.subtype}"
    )

    if info.duration < 1.0:
        raise PreprocessingError(f"Audio too short ({info.duration:.2f}s). Minimum 1 second required.")
    if info.duration > 7200:
        raise PreprocessingError(f"Audio too long ({info.duration:.0f}s). Max 2 hours supported.")

    # --- Load with librosa (handles resampling + mono conversion) ---
    audio, sr = librosa.load(str(raw_wav), sr=TARGET_SR, mono=True)
    logger.info(f"Loaded with librosa: {len(audio)} samples @ {sr}Hz (mono)")

    # --- Validate no NaN/Inf from corrupted files ---
    if not np.isfinite(audio).all():
        raise PreprocessingError("Audio contains NaN or Inf values — file may be corrupted")

    # --- Trim silence from edges ---
    audio_trimmed, trim_indices = librosa.effects.trim(audio, top_db=30)
    trim_start = trim_indices[0] / sr
    trim_end = (len(audio) - trim_indices[1]) / sr
    logger.info(f"Trimmed silence: {trim_start:.2f}s from start, {trim_end:.2f}s from end")

    # --- Peak normalization ---
    peak = np.abs(audio_trimmed).max()
    if peak > 0:
        audio_normalized = audio_trimmed / peak
    else:
        raise PreprocessingError("Audio is silent (all zeros) — nothing to process")

    # --- Save processed WAV with soundfile ---
    sf.write(str(processed_wav), audio_normalized, TARGET_SR, subtype="PCM_16")
    logger.info(f"Saved processed.wav: {processed_wav.stat().st_size // 1024} KB")

    # --- Verify with torchaudio (second opinion) ---
    waveform, sample_rate = torchaudio.load(str(processed_wav))
    assert sample_rate == TARGET_SR, f"SR mismatch after save: {sample_rate}"
    assert waveform.shape[0] == TARGET_CHANNELS, f"Channel mismatch after save: {waveform.shape[0]}"
    logger.info(f"torchaudio verification: shape={waveform.shape}, sr={sample_rate}Hz ✓")

    # --- Compute audio features for metadata ---
    duration = waveform.shape[1] / sample_rate
    rms_db = 20 * np.log10(waveform.numpy().std() + 1e-8)

    ctx["processed_wav"] = processed_wav
    ctx["audio_meta"] = {
        "original_sr": info.samplerate,
        "original_channels": info.channels,
        "original_format": info.format,
        "processed_sr": TARGET_SR,
        "duration_seconds": round(duration, 2),
        "rms_db": round(float(rms_db), 2),
        "num_samples": waveform.shape[1],
    }

    logger.info(f"Preprocessing done: {duration:.1f}s audio ready for ASR + diarization")
    return ctx
