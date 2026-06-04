"""
Stage 5 — Speech Emotion Recognition
Classifies each diarized speech segment by emotion using a
wav2vec2-based model from HuggingFace Transformers.

Model: ehcalabres/wav2vec2-lg-xlsr-en-speech-emotion-recognition
Labels: neutral, happy, sad, angry, fearful, surprised, disgusted

For each speaker turn from diarization, we:
1. Slice the audio to that segment's time window
2. Run model inference
3. Tag segment with emotion label + confidence score
"""

import json
import numpy as np
import torch
import torchaudio
import soundfile as sf
from pathlib import Path
from transformers import pipeline as hf_pipeline, AutoFeatureExtractor, AutoModelForAudioClassification
from utils.logger import get_logger
from utils.errors import EmotionTaggingError

logger = get_logger(__name__)

EMOTION_MODEL = "ehcalabres/wav2vec2-lg-xlsr-en-speech-emotion-recognition"
TARGET_SR = 16_000
MIN_SEGMENT_DURATION = 0.5   # seconds — skip very short segments
MAX_SEGMENT_DURATION = 30.0  # seconds — cap long segments for inference speed


def tag_emotions(ctx: dict) -> dict:
    """
    For each diarized segment, slice audio and run emotion inference.
    Merges emotion labels back onto diarization segments.
    """
    processed_wav: Path = ctx["processed_wav"]
    diarization_segments: list = ctx["diarization_segments"]
    workspace: Path = ctx["workspace"]
    emotions_path = workspace / "emotions.json"

    if not diarization_segments:
        raise EmotionTaggingError("No diarization segments to tag")

    # --- Load audio into memory once (avoid repeated I/O) ---
    audio_np, sr = sf.read(str(processed_wav), dtype="float32")
    if sr != TARGET_SR:
        raise EmotionTaggingError(f"Expected {TARGET_SR}Hz audio, got {sr}Hz. Run preprocessing first.")
    logger.info(f"Loaded audio for emotion tagging: {len(audio_np)} samples, {sr}Hz")

    # --- Load emotion classification pipeline ---
    device = 0 if torch.cuda.is_available() else -1  # HF pipeline device format
    logger.info(f"Loading emotion model: {EMOTION_MODEL}")
    try:
        emotion_pipe = hf_pipeline(
            "audio-classification",
            model=EMOTION_MODEL,
            device=device,
        )
    except Exception as e:
        raise EmotionTaggingError(f"Failed to load emotion model: {e}")

    # --- Tag each segment ---
    tagged_segments = []
    skipped = 0

    for i, seg in enumerate(diarization_segments):
        start_sample = int(seg["start"] * sr)
        end_sample = int(seg["end"] * sr)
        duration = seg["end"] - seg["start"]

        # Skip too-short segments (not enough context for emotion)
        if duration < MIN_SEGMENT_DURATION:
            skipped += 1
            tagged_segments.append({**seg, "emotion": "unknown", "emotion_confidence": 0.0})
            continue

        # Cap very long segments at MAX_SEGMENT_DURATION from start
        if duration > MAX_SEGMENT_DURATION:
            end_sample = start_sample + int(MAX_SEGMENT_DURATION * sr)

        # Slice audio for this segment
        segment_audio = audio_np[start_sample:end_sample]

        try:
            predictions = emotion_pipe(
                {"array": segment_audio, "sampling_rate": sr},
                top_k=3,
            )
            top = predictions[0]
            emotion_label = top["label"].lower()
            emotion_score = round(top["score"], 4)

            all_scores = {p["label"].lower(): round(p["score"], 4) for p in predictions}

        except Exception as e:
            logger.warning(f"Emotion inference failed for segment {i}: {e}")
            emotion_label = "unknown"
            emotion_score = 0.0
            all_scores = {}

        tagged_segments.append({
            **seg,
            "emotion": emotion_label,
            "emotion_confidence": emotion_score,
            "emotion_scores": all_scores,
        })

        if (i + 1) % 10 == 0:
            logger.info(f"Emotion tagging: {i + 1}/{len(diarization_segments)} segments done")

    logger.info(
        f"Emotion tagging complete: {len(tagged_segments)} segments tagged, "
        f"{skipped} skipped (too short)"
    )

    # --- Emotion distribution summary ---
    emotion_counts = {}
    for seg in tagged_segments:
        e = seg.get("emotion", "unknown")
        emotion_counts[e] = emotion_counts.get(e, 0) + 1
    logger.info(f"Emotion distribution: {emotion_counts}")

    with open(emotions_path, "w") as f:
        json.dump({
            "model": EMOTION_MODEL,
            "emotion_distribution": emotion_counts,
            "segments": tagged_segments,
        }, f, indent=2)

    ctx["tagged_segments"] = tagged_segments
    ctx["emotion_distribution"] = emotion_counts
    ctx["emotions_path"] = emotions_path
    return ctx
