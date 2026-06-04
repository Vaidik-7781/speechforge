"""
Stage 6 — Structured Output Export
Merges transcript, diarization, and emotion data into clean outputs
consumable by downstream TTS/ASR training pipelines.

Outputs:
  annotations.json  — full merged record per segment
  diarization.rttm  — standard RTTM (already written in stage 4)
  summary.csv       — tabular: start,end,speaker,text,emotion,confidence
"""

import csv
import json
from pathlib import Path
from utils.logger import get_logger

logger = get_logger(__name__)


def export_results(ctx: dict) -> dict:
    """
    Merge transcript segments with diarization + emotion tags.
    Aligns by timestamp overlap (IoU-style matching).
    """
    workspace: Path = ctx["workspace"]
    transcript_data: dict = ctx.get("transcript_data", {})
    tagged_segments: list = ctx.get("tagged_segments", [])

    annotations_path = workspace / "annotations.json"
    summary_csv_path = workspace / "summary.csv"

    transcript_segments = transcript_data.get("segments", [])

    # --- Merge: assign speaker + emotion to each transcript segment ---
    merged = []
    for t_seg in transcript_segments:
        t_start, t_end = t_seg["start"], t_seg["end"]
        t_duration = t_end - t_start

        # Find best-overlapping diarization segment
        best_speaker = "UNKNOWN"
        best_overlap = 0.0
        best_emotion = "unknown"
        best_emotion_conf = 0.0

        for d_seg in tagged_segments:
            overlap = _overlap(t_start, t_end, d_seg["start"], d_seg["end"])
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = d_seg["speaker"]
                best_emotion = d_seg.get("emotion", "unknown")
                best_emotion_conf = d_seg.get("emotion_confidence", 0.0)

        coverage = best_overlap / t_duration if t_duration > 0 else 0
        merged.append({
            "start": t_start,
            "end": t_end,
            "speaker": best_speaker,
            "text": t_seg["text"],
            "emotion": best_emotion,
            "emotion_confidence": best_emotion_conf,
            "speaker_coverage": round(coverage, 3),
            "words": t_seg.get("words", []),
        })

    # --- Build final annotations.json ---
    annotations = {
        "job_id": ctx["job_id"],
        "source": ctx["source"],
        "language": ctx.get("detected_language", "unknown"),
        "language_name": transcript_data.get("language_name", ""),
        "audio_meta": ctx.get("audio_meta", {}),
        "num_segments": len(merged),
        "num_speakers": len(set(s["speaker"] for s in merged)),
        "emotion_distribution": ctx.get("emotion_distribution", {}),
        "full_text": transcript_data.get("full_text", ""),
        "segments": merged,
    }

    with open(annotations_path, "w", encoding="utf-8") as f:
        json.dump(annotations, f, ensure_ascii=False, indent=2)
    logger.info(f"Saved annotations.json: {len(merged)} segments")

    # --- Write summary.csv ---
    with open(summary_csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "start", "end", "duration", "speaker",
            "text", "emotion", "emotion_confidence", "speaker_coverage",
        ])
        writer.writeheader()
        for seg in merged:
            writer.writerow({
                "start": seg["start"],
                "end": seg["end"],
                "duration": round(seg["end"] - seg["start"], 3),
                "speaker": seg["speaker"],
                "text": seg["text"],
                "emotion": seg["emotion"],
                "emotion_confidence": seg["emotion_confidence"],
                "speaker_coverage": seg["speaker_coverage"],
            })
    logger.info(f"Saved summary.csv: {len(merged)} rows")

    ctx["annotations_path"] = annotations_path
    ctx["summary_csv_path"] = summary_csv_path
    logger.info(f"Export complete for job {ctx['job_id']}")
    return ctx


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Return overlap duration in seconds between two time intervals."""
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))
