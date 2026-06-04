"""
Idempotency & Job State Management
Persists job state to disk so pipelines can resume mid-run.
Each stage writes a .stage_done checkpoint on success.
"""

import json
import threading
from pathlib import Path
from datetime import datetime, timezone


class JobStore:
    """
    Thread-safe JSON-backed job store.
    Tracks job status, current stage, and per-stage completion.
    """

    def __init__(self, path: str = "data/jobs.json"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if not self.path.exists():
            self._write({})

    def create(self, job_id: str, source: str, language: str) -> dict:
        with self._lock:
            jobs = self._read()
            jobs[job_id] = {
                "job_id": job_id,
                "source": source,
                "language": language,
                "status": "queued",
                "current_stage": None,
                "progress": 0,
                "error": None,
                "completed_stages": [],
                "created_at": _now(),
                "updated_at": _now(),
            }
            self._write(jobs)
        return jobs[job_id]

    def update(self, job_id: str, **kwargs) -> None:
        with self._lock:
            jobs = self._read()
            if job_id not in jobs:
                return
            jobs[job_id].update(kwargs)
            jobs[job_id]["updated_at"] = _now()
            self._write(jobs)

    def mark_stage_done(self, job_id: str, stage_key: str) -> None:
        """Mark a pipeline stage as complete (idempotency checkpoint)."""
        with self._lock:
            jobs = self._read()
            if job_id not in jobs:
                return
            done = jobs[job_id].setdefault("completed_stages", [])
            if stage_key not in done:
                done.append(stage_key)
            jobs[job_id]["updated_at"] = _now()
            self._write(jobs)

    def stage_done(self, job_id: str, stage_key: str) -> bool:
        """Check if a stage has already been completed (for resume logic)."""
        job = self.get(job_id)
        if not job:
            return False
        return stage_key in job.get("completed_stages", [])

    def get(self, job_id: str) -> dict | None:
        return self._read().get(job_id)

    def list_all(self) -> list[dict]:
        jobs = self._read()
        return sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (json.JSONDecodeError, FileNotFoundError):
            return {}

    def _write(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=2))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
