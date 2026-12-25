from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from db import Profile, Sample, Speaker, User, log
from pipeline import audio as av
from pipeline.identify import MATCH, POSSIBLE, profile_scores
from security import current_user, get_db, open_vector, seal_vector
from worker import voiceprint

router = APIRouter(prefix="/api/voices", tags=["voices"])
MAX_SAMPLE_MB = 50
MAX_SAMPLES = 10


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def owned(profile_id: str, user: User, db: Session) -> Profile:
    p = db.get(Profile, profile_id)
    if not p or p.user_id != user.id:
        raise HTTPException(404, "This voice is not registered.")
    return p


def by_name(db: Session, user: User, name: str) -> Profile | None:
    """Names are encrypted, so they are compared here and not in SQL."""
    return next((p for p in db.query(Profile).filter_by(user_id=user.id) if p.name.casefold() == name.strip().casefold()), None)


def as_dict(p: Profile, heard: int = 0) -> dict:
    return {"id": p.id, "name": p.name, "consent_at": p.consent_at.isoformat() + "Z", "created_at": p.created_at.isoformat() + "Z",
            "seconds": round(sum(s.seconds for s in p.samples), 1), "heard_in": heard,
            "samples": [{"id": s.id, "seconds": s.seconds, "snr": s.snr, "source": s.source, "created_at": s.created_at.isoformat() + "Z",
                         "quality": "good" if s.seconds >= 10 and s.snr >= 18 else "fair" if s.seconds >= 6 and s.snr >= 10 else "weak"}
                        for s in p.samples]}


def read_clip(path: Path):
    return voiceprint(av.decode(path, 180))


def add_sample(db: Session, p: Profile, path: Path, source: str) -> None:
    vec, seconds, snr = read_clip(path)
    db.add(Sample(profile_id=p.id, voiceprint=seal_vector(vec), seconds=round(seconds, 1), snr=round(snr, 1), source=source[:200]))


def _receive(file: UploadFile, tmp: str) -> Path:
    path = Path(tmp) / f"clip{Path(file.filename or '').suffix.lower()[:8]}"
    size = 0
    with open(path, "wb") as out:
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_SAMPLE_MB * 1024 * 1024:
                raise HTTPException(413, f"Voice samples can be up to {MAX_SAMPLE_MB} MB.")
            out.write(chunk)
    if not size:
        raise HTTPException(422, "The sample is empty.")
    return path


@router.get("")
def listing(user: User = Depends(current_user), db: Session = Depends(get_db)):
    heard = dict(db.query(Speaker.profile_id, func.count(func.distinct(Speaker.recording_id)))
                 .filter(Speaker.profile_id.isnot(None), Speaker.state.in_(["matched", "manual"])).group_by(Speaker.profile_id).all())
    return [as_dict(p, heard.get(p.id, 0)) for p in sorted(db.query(Profile).filter_by(user_id=user.id), key=lambda p: p.name.casefold())]


@router.post("", status_code=201)
def register(name: str = Form(..., min_length=1, max_length=80), consent: bool = Form(False), file: UploadFile = File(...),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not consent:
        raise HTTPException(422, "Confirm that this person agreed to have their voice registered.")
    name = name.strip()
    if not name:
        raise HTTPException(422, "Enter a name.")
    if by_name(db, user, name):
        raise HTTPException(409, f"{name} is already registered. Add another sample to that voice instead.")
    p = Profile(user_id=user.id, name=name)
    db.add(p)
    db.flush()
    with tempfile.TemporaryDirectory(prefix="speechforge-") as tmp:
        add_sample(db, p, _receive(file, tmp), Path(file.filename or "sample").name)
    log(db, user.id, "Registered a voice", name)
    db.commit()
    return as_dict(p)


@router.post("/identify")
def identify_clip(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who does this clip sound like? Nothing is stored."""
    with tempfile.TemporaryDirectory(prefix="speechforge-") as tmp:
        vec, seconds, _ = read_clip(_receive(file, tmp))
    rows = []
    for p in db.query(Profile).filter_by(user_id=user.id):
        if p.samples:
            score = profile_scores(vec, [open_vector(s.voiceprint) for s in p.samples])
            rows.append({"id": p.id, "name": p.name, "score": round(max(0.0, score), 3),
                         "state": "matched" if score >= MATCH else "possible" if score >= POSSIBLE else "unknown"})
    return {"seconds": round(seconds, 1), "threshold": MATCH, "results": sorted(rows, key=lambda x: -x["score"])}


@router.post("/{profile_id}/samples", status_code=201)
def more(profile_id: str, file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned(profile_id, user, db)
    if len(p.samples) >= MAX_SAMPLES:
        raise HTTPException(422, f"A voice can have up to {MAX_SAMPLES} samples. Remove one first.")
    with tempfile.TemporaryDirectory(prefix="speechforge-") as tmp:
        vec, seconds, snr = read_clip(_receive(file, tmp))
    if p.samples:
        score = profile_scores(vec, [open_vector(s.voiceprint) for s in p.samples])
        if score < POSSIBLE:
            raise HTTPException(422, f"This sample does not sound like {p.name}'s other samples, so it was not added.")
    db.add(Sample(profile_id=p.id, voiceprint=seal_vector(vec), seconds=round(seconds, 1), snr=round(snr, 1),
                  source=Path(file.filename or "sample").name[:200]))
    db.commit()
    db.refresh(p)
    return as_dict(p)


@router.patch("/{profile_id}")
def rename(profile_id: str, body: Rename, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned(profile_id, user, db)
    name = body.name.strip() or p.name
    if (by_name(db, user, name) or p).id != p.id:
        raise HTTPException(409, f"{name} is already registered.")
    p.name = name
    db.query(Speaker).filter(Speaker.profile_id == p.id, Speaker.state.in_(["matched", "manual"])).update({"name": name, "profile_name": name})
    db.commit()
    return as_dict(p)


@router.delete("/{profile_id}/samples/{sample_id}")
def remove_sample(profile_id: str, sample_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned(profile_id, user, db)
    s = db.get(Sample, sample_id)
    if not s or s.profile_id != p.id:
        raise HTTPException(404, "This sample does not exist.")
    if len(p.samples) == 1:
        raise HTTPException(422, "This is the only sample. Delete the voice instead.")
    db.delete(s)
    db.commit()
    db.refresh(p)
    return as_dict(p)


@router.delete("/{profile_id}", status_code=204)
def remove(profile_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned(profile_id, user, db)
    log(db, user.id, "Deleted a voice", p.name)
    db.query(Speaker).filter_by(profile_id=p.id).update({"score": None})
    db.delete(p)
    db.commit()
    return Response(status_code=204)
