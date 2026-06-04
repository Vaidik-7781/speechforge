"""
Stage 4 — Speaker Diarization
Determines "who spoke when" using pyannote.audio.
Outputs standard RTTM (Rich Transcription Time Mark) format
used in ASR/TTS training data pipelines.

RTTM Format:
  SPEAKER <file> <channel> <start> <duration> <NA> <NA> <speaker_id> <NA> <NA>

Example:
  SPEAKER audio 1 0.000 3.420 <NA> <NA> SPEAKER_00 <NA> <NA>
  SPEAKER audio 1 3.500 2.100 <NA> <NA> SPEAKER_01 <NA> <NA>
"""

import json
from pathlib import Path
from utils.logger import get_logger
from utils.errors import DiarizationError

logger = get_logger(__name__)


def diarize_audio(ctx: dict) -> dict:
    """
    Run pyannote speaker diarization on processed audio.
    Requires HuggingFace token for pyannote model access.
    Outputs: RTTM file + diarization segments in ctx.
    """
    processed_wav: Path = ctx["processed_wav"]
    workspace: Path = ctx["workspace"]
    num_speakers: int | None = ctx.get("num_speakers")

    rttm_path = workspace / "diarization.rttm"
    diarize_json_path = workspace / "diarization.json"

    # --- Load pyannote pipeline ---
    # NOTE: Requires HF_TOKEN env var for gated model access
    # Set: export HF_TOKEN=hf_your_token_here
    import os
    hf_token = os.environ.get("HF_TOKEN")
    if not hf_token:
        raise DiarizationError(
            "HF_TOKEN environment variable not set. "
            "Required for pyannote.audio model access. "
            "Get token at: https://huggingface.co/settings/tokens"
        )

    try:
        from pyannote.audio import Pipeline
        import torch
    except ImportError:
        raise DiarizationError("pyannote.audio not installed. Run: pip install pyannote.audio")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    logger.info(f"Loading pyannote/speaker-diarization-3.1 on {device}")

    pipeline = Pipeline.from_pretrained(
        "pyannote/speaker-diarization-3.1",
        use_auth_token=hf_token,
    )
    pipeline = pipeline.to(torch.device(device))

    # --- Run diarization ---
    diarize_kwargs = {}
    if num_speakers:
        diarize_kwargs["num_speakers"] = num_speakers
        logger.info(f"Diarizing with speaker count hint: {num_speakers}")
    else:
        logger.info("Diarizing with auto speaker count detection")

    try:
        diarization = pipeline(str(processed_wav), **diarize_kwargs)
    except Exception as e:
        raise DiarizationError(f"pyannote pipeline failed: {e}")

    # --- Write RTTM file ---
    segments = []
    with open(rttm_path, "w") as f:
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            start = round(turn.start, 3)
            duration = round(turn.end - turn.start, 3)
            if duration < 0.1:
                continue  # skip sub-100ms fragments

            rttm_line = (
                f"SPEAKER audio 1 {start:.3f} {duration:.3f} "
                f"<NA> <NA> {speaker} <NA> <NA>"
            )
            f.write(rttm_line + "\n")
            segments.append({
                "start": start,
                "end": round(turn.end, 3),
                "duration": duration,
                "speaker": speaker,
            })

    if not segments:
        raise DiarizationError("Diarization returned no speaker segments")

    # --- Validate: coverage vs audio duration ---
    audio_duration = ctx["audio_meta"]["duration_seconds"]
    covered = sum(s["duration"] for s in segments)
    coverage_pct = (covered / audio_duration) * 100
    logger.info(
        f"Diarization: {len(segments)} turns, "
        f"{len(set(s['speaker'] for s in segments))} speakers, "
        f"{coverage_pct:.1f}% coverage"
    )
    if coverage_pct < 10:
        logger.warning(f"Low diarization coverage ({coverage_pct:.1f}%). Check audio quality.")

    # --- Save JSON for downstream merge ---
    with open(diarize_json_path, "w") as f:
        json.dump({
            "num_speakers": len(set(s["speaker"] for s in segments)),
            "coverage_pct": round(coverage_pct, 2),
            "segments": segments,
        }, f, indent=2)

    logger.info(f"RTTM saved: {rttm_path} | JSON saved: {diarize_json_path}")

    ctx["rttm_path"] = rttm_path
    ctx["diarization_segments"] = segments
    return ctx


def parse_rttm(rttm_path: Path) -> list[dict]:
    """
    Parse an RTTM file into a list of segment dicts.
    Useful for validation and downstream merging.
    """
    segments = []
    with open(rttm_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 9 or parts[0] != "SPEAKER":
                continue
            segments.append({
                "start": float(parts[3]),
                "duration": float(parts[4]),
                "end": round(float(parts[3]) + float(parts[4]), 3),
                "speaker": parts[7],
            })
    return segments
