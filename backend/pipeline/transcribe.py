"""
Stage 3 — ASR Transcription with OpenAI Whisper
Supports multilingual transcription including Indian languages:
Hindi (hi), Tamil (ta), Telugu (te), Bengali (bn), Kannada (kn),
Malayalam (ml), Marathi (mr), Gujarati (gu), Punjabi (pa), English (en)

Outputs word-level and segment-level JSON with timestamps.
"""

import json
import whisper
import torch
import numpy as np
from pathlib import Path
from utils.logger import get_logger
from utils.errors import TranscriptionError

logger = get_logger(__name__)

# Sarvam-relevant Indian languages supported by Whisper
INDIAN_LANGUAGES = {
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ur": "Urdu",
    "en": "English",
}

# Model size tradeoffs: tiny (fast) → medium (balanced) → large-v3 (best accuracy)
DEFAULT_MODEL = "medium"


def transcribe_audio(ctx: dict) -> dict:
    """
    Run Whisper ASR on processed audio.
    Auto-detects language or uses ctx['language'] hint.
    Outputs timestamped segments and word-level alignment.
    """
    processed_wav: Path = ctx["processed_wav"]
    workspace: Path = ctx["workspace"]
    language_hint: str = ctx.get("language", "auto")

    transcript_path = workspace / "transcript.json"

    # --- Load Whisper model ---
    device = "cuda" if torch.cuda.is_available() else "cpu"
    logger.info(f"Loading Whisper '{DEFAULT_MODEL}' model on {device}")
    model = whisper.load_model(DEFAULT_MODEL, device=device)

    # --- Transcribe ---
    whisper_kwargs = {
        "word_timestamps": True,   # Enable word-level alignment
        "verbose": False,
        "task": "transcribe",      # "transcribe" keeps original language; "translate" → English
        "condition_on_previous_text": True,
        "temperature": 0.0,        # Greedy decoding for consistency
        "compression_ratio_threshold": 2.4,
        "logprob_threshold": -1.0,
        "no_speech_threshold": 0.6,
    }

    if language_hint != "auto":
        whisper_kwargs["language"] = language_hint

    logger.info(f"Starting Whisper transcription (language={'auto-detect' if language_hint == 'auto' else language_hint})")
    result = model.transcribe(str(processed_wav), **whisper_kwargs)

    # --- Extract results ---
    detected_lang = result.get("language", "unknown")
    segments = result.get("segments", [])

    if not segments:
        raise TranscriptionError("Whisper returned no segments — audio may be silent or unsupported language")

    logger.info(
        f"Transcription complete: lang={detected_lang} "
        f"({INDIAN_LANGUAGES.get(detected_lang, detected_lang)}), "
        f"{len(segments)} segments"
    )

    # --- Build structured transcript output ---
    structured_segments = []
    for seg in segments:
        structured_seg = {
            "id": seg["id"],
            "start": round(seg["start"], 3),
            "end": round(seg["end"], 3),
            "text": seg["text"].strip(),
            "avg_logprob": round(seg.get("avg_logprob", 0.0), 4),
            "no_speech_prob": round(seg.get("no_speech_prob", 0.0), 4),
            "words": [
                {
                    "word": w["word"].strip(),
                    "start": round(w["start"], 3),
                    "end": round(w["end"], 3),
                    "probability": round(w.get("probability", 0.0), 4),
                }
                for w in seg.get("words", [])
            ],
        }
        structured_segments.append(structured_seg)

    transcript_data = {
        "language": detected_lang,
        "language_name": INDIAN_LANGUAGES.get(detected_lang, detected_lang),
        "model": DEFAULT_MODEL,
        "device": device,
        "num_segments": len(structured_segments),
        "full_text": " ".join(s["text"] for s in structured_segments),
        "segments": structured_segments,
    }

    with open(transcript_path, "w", encoding="utf-8") as f:
        json.dump(transcript_data, f, ensure_ascii=False, indent=2)

    logger.info(f"Transcript saved: {transcript_path} ({len(structured_segments)} segments, lang={detected_lang})")

    ctx["transcript_path"] = transcript_path
    ctx["transcript_data"] = transcript_data
    ctx["detected_language"] = detected_lang
    return ctx
