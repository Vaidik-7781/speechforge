"""
SpeechForge — Speech Data Annotation Pipeline
FastAPI backend entry point
"""

import asyncio
import uuid
from pathlib import Path
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pipeline.acquire import acquire_audio
from pipeline.preprocess import preprocess_audio
from pipeline.transcribe import transcribe_audio
from pipeline.diarize import diarize_audio
from pipeline.emotion import tag_emotions
from pipeline.export import export_results
from utils.logger import get_logger
from utils.idempotency import JobStore

logger = get_logger(__name__)
app = FastAPI(title="SpeechForge API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

job_store = JobStore(path="data/jobs.json")

PIPELINE_STAGES = [
    ("acquire",     "Downloading & extracting audio",    acquire_audio),
    ("preprocess",  "Normalizing audio (16kHz mono WAV)", preprocess_audio),
    ("transcribe",  "Whisper ASR — multilingual",        transcribe_audio),
    ("diarize",     "Speaker diarization → RTTM",        diarize_audio),
    ("emotion",     "Emotion tagging per segment",       tag_emotions),
    ("export",      "Exporting JSON / RTTM / CSV",       export_results),
]


class JobRequest(BaseModel):
    source: str          # YouTube URL or local file path
    language: str = "auto"   # "auto", "hi", "ta", "te", "bn", "en", ...
    num_speakers: int | None = None  # hint for diarization


async def run_pipeline(job_id: str, source: str, language: str, num_speakers: int | None):
    """Execute the full annotation pipeline with stage checkpointing."""
    workspace = Path(f"data/jobs/{job_id}")
    workspace.mkdir(parents=True, exist_ok=True)

    ctx = {
        "job_id": job_id,
        "source": source,
        "language": language,
        "num_speakers": num_speakers,
        "workspace": workspace,
    }

    for stage_key, stage_label, stage_fn in PIPELINE_STAGES:
        # Idempotency: skip already-completed stages on resume
        if job_store.stage_done(job_id, stage_key):
            logger.info(f"[{job_id}] Skipping completed stage: {stage_key}")
            continue

        logger.info(f"[{job_id}] Starting stage: {stage_key}")
        job_store.update(job_id, status="running", current_stage=stage_label, progress=_stage_pct(stage_key))

        try:
            ctx = await asyncio.to_thread(stage_fn, ctx)
            job_store.mark_stage_done(job_id, stage_key)
            logger.info(f"[{job_id}] Completed stage: {stage_key}")

        except Exception as exc:
            logger.error(f"[{job_id}] Stage '{stage_key}' failed: {exc}", exc_info=True)
            job_store.update(job_id, status="failed", error=str(exc), current_stage=stage_key)
            return

    job_store.update(job_id, status="done", progress=100, current_stage="complete")
    logger.info(f"[{job_id}] Pipeline complete.")


def _stage_pct(stage_key: str) -> int:
    keys = [s[0] for s in PIPELINE_STAGES]
    idx = keys.index(stage_key)
    return int((idx / len(keys)) * 100)


@app.post("/jobs", status_code=202)
async def create_job(req: JobRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())[:8]
    job_store.create(job_id, source=req.source, language=req.language)
    background_tasks.add_task(run_pipeline, job_id, req.source, req.language, req.num_speakers)
    logger.info(f"Job created: {job_id} | source={req.source}")
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}")
async def get_job(job_id: str):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/jobs")
async def list_jobs():
    return job_store.list_all()


@app.get("/jobs/{job_id}/export/{fmt}")
async def export_job(job_id: str, fmt: str):
    """Download annotation output. fmt: json | rttm | csv"""
    job = job_store.get(job_id)
    if not job or job["status"] != "done":
        raise HTTPException(status_code=404, detail="Job not done or not found")

    workspace = Path(f"data/jobs/{job_id}")
    file_map = {
        "json":  workspace / "annotations.json",
        "rttm":  workspace / "diarization.rttm",
        "csv":   workspace / "summary.csv",
    }
    if fmt not in file_map:
        raise HTTPException(status_code=400, detail=f"Unknown format: {fmt}. Use json|rttm|csv")

    path = file_map[fmt]
    if not path.exists():
        raise HTTPException(status_code=404, detail="Output file not found")

    return FileResponse(path, filename=path.name)
