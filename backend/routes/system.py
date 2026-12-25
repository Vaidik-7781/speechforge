from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException

import config
from db import User
from engine.registry import SPECS
from engine.runtime import threads
from pipeline.transcribe import LANGUAGES
from security import current_user
from worker import store, worker

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health():
    needed = [k for k, s in SPECS.items() if s.kind != "asr"] + [f"whisper-{config.DEFAULT_ASR}"]
    missing = [k for k in needed if not store.installed(k)]
    return {"status": "ok", "models_ready": not missing, "missing_models": missing, "busy": worker.current is not None}


@router.get("/config")
def public_config():
    return {"signup": config.ALLOW_SIGNUP, "links": config.ALLOW_LINKS, "max_upload_mb": config.MAX_UPLOAD_MB, "max_minutes": config.MAX_MINUTES,
            "languages": [{"code": k, "name": v} for k, v in LANGUAGES.items()], "default_model": config.DEFAULT_ASR}


@router.get("/models")
def models(user: User = Depends(current_user)):
    return {"threads": threads(), "models": [
        {"key": k, "kind": s.kind, "label": s.label, "note": s.note, "license": s.license, "download_mb": s.download_mb,
         "installed": store.installed(k), "progress": store.progress.get(k), "error": store.errors.get(k)} for k, s in SPECS.items()]}


@router.post("/models/{key}/install", status_code=202)
def install(key: str, user: User = Depends(current_user)):
    if key not in SPECS:
        raise HTTPException(404, "Unknown model.")
    if not store.installed(key) and key not in store.progress:
        store.progress[key] = 0.0

        def job():
            try:
                store.ensure(key)
            except Exception:
                pass                       # the reason is kept in store.errors and shown in the UI
        threading.Thread(target=job, daemon=True).start()
    return {"ok": True}
