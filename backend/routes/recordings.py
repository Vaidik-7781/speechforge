from __future__ import annotations

import re
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

import config
from db import Profile, Recording, Sample, Segment, Speaker, User, log, new_id, now
from pipeline import export as ex
from pipeline.acquire import EXTENSIONS, check_link
from pipeline.align import move_turns
from pipeline.insights import build as build_insights
from pipeline.metrics import diarization_error_rate, parse_rttm, word_error_rate
from pipeline.transcribe import LANGUAGES
from search import index
from security import SealedFile, current_user, get_db, open_vector, seal_vector
from worker import STAGES, asr_key, folder, remove_files, worker

router = APIRouter(prefix="/api/recordings", tags=["recordings"])


class Options(BaseModel):
    model: str = Field(config.DEFAULT_ASR, pattern="^(tiny|base|small|turbo)$")
    language: str = Field("auto", max_length=8)
    speakers: int | None = Field(None, ge=1, le=12)
    noise: str = Field("auto", pattern="^(auto|on|off)$")
    tone: bool = True
    translate: bool = False

    def checked(self) -> dict:
        if self.language != "auto" and self.language not in LANGUAGES:
            raise HTTPException(422, "That language is not in the list.")
        return self.model_dump()


class LinkRequest(Options):
    url: str = Field(max_length=2000)
    title: str | None = Field(None, max_length=200)
    consent: bool = False


class ProcessRequest(Options):
    consent: bool = False


class DemoRequest(BaseModel):
    voices: bool = True


class RecordingPatch(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class SpeakerPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    profile_id: str | None = None
    reject: bool = False


class Merge(BaseModel):
    source: str
    target: str


class Enroll(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    consent: bool


class SegmentPatch(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=5000)
    speaker_id: str | None = None
    starred: bool | None = None
    note: str | None = Field(None, max_length=2000)


class Split(BaseModel):
    word: int = Field(ge=1)
    speaker_id: str | None = None


class Evaluation(BaseModel):
    text: str | None = Field(None, max_length=400_000)
    rttm: str | None = Field(None, max_length=2_000_000)
    collar: float = Field(0.25, ge=0, le=1)


CONSENT_NEEDED = "Confirm that everyone in the recording agreed to be recorded and transcribed."


# ── helpers ──────────────────────────────────────────────────────────────


def owned(rec_id: str, user: User, db: Session) -> Recording:
    r = db.get(Recording, rec_id)
    if not r or r.user_id != user.id:
        raise HTTPException(404, "This recording does not exist or was deleted.")
    return r


def finished(rec_id: str, user: User, db: Session) -> Recording:
    r = owned(rec_id, user, db)
    if r.status != "done":
        raise HTTPException(409, "This recording is still being processed.")
    return r


def speaker_of(r: Recording, speaker_id: str, db: Session) -> Speaker:
    s = db.get(Speaker, speaker_id)
    if not s or s.recording_id != r.id:
        raise HTTPException(404, "This speaker is not part of the recording.")
    return s


def card(r: Recording, speakers: list[Speaker] | None = None, sentences: int | None = None) -> dict:
    labels = {k: label for k, label, _ in STAGES}
    return {
        "id": r.id, "title": r.title, "kind": r.kind, "source": r.source if r.kind == "link" else "", "status": r.status,
        "stage": r.stage, "stage_label": labels.get(r.stage, "Waiting for its turn" if r.status == "queued" else ""),
        "progress": r.progress, "error": r.error, "language": r.language, "language_name": LANGUAGES.get(r.language or "", r.language),
        "duration": r.duration, "created_at": r.created_at.isoformat() + "Z",
        "finished_at": r.finished_at.isoformat() + "Z" if r.finished_at else None,
        "speakers": [{"id": s.id, "idx": s.idx, "name": s.name, "state": s.state} for s in (speakers if speakers is not None else r.speakers)],
        "sentences": sentences, "options": r.options, "consent_at": r.consent_at.isoformat() + "Z" if r.consent_at else None, "strip": strip(r.turns, r.duration) if r.status == "done" else [],
    }


def strip(turns: list, duration: float, bins: int = 96) -> list[int]:
    """Who spoke most in each slice of the recording, for the thumbnail in the list. -1 is silence."""
    if not turns or not duration:
        return []
    width = duration / bins
    share: list[dict[int, float]] = [{} for _ in range(bins)]
    for a, b, k in turns:
        for i in range(max(0, int(a / width)), min(bins, int(b / width) + 1)):
            part = min(b, (i + 1) * width) - max(a, i * width)
            if part > 0:
                share[i][k] = share[i].get(k, 0) + part
    return [max(c, key=c.get) if c and max(c.values()) > 0.2 * width else -1 for c in share]


def seg_dict(s: Segment, names: dict[str, str]) -> dict:
    return {"id": s.id, "speaker_id": s.speaker_id, "speaker": names.get(s.speaker_id, "Unknown"), "start": s.start, "end": s.end,
            "text": s.text, "words": s.words, "confidence": s.confidence, "overlap": s.overlap, "tone": s.tone, "tone_score": s.tone_score,
            "translation": s.translation, "edited": s.edited, "starred": s.starred, "note": s.note}


def full(r: Recording) -> dict:
    names = {s.id: s.name for s in r.speakers}
    segs = [seg_dict(s, names) for s in r.segments]
    speakers = [{"id": s.id, "idx": s.idx, "name": s.name, "state": s.state, "score": s.score, "profile_id": s.profile_id,
                 "profile_name": s.profile_name, "can_enroll": s.voiceprint is not None} for s in r.speakers]
    done = r.status == "done"
    return {**card(r, r.speakers, len(segs)), "speakers": speakers, "segments": segs, "audio": r.audio, "peaks": r.peaks, "turns": r.turns,
            "language_prob": r.language_prob, "stages": r.stages,
            "stage_list": [{"key": k, "label": label} for k, label, _ in STAGES if _runs(k, r.options or {})],
            "insights": build_insights(segs, speakers, r.turns, r.duration) if done and segs else None,
            "has_clean": (folder(r.id) / "clean.m4a.sf").exists()}


def _runs(key: str, options: dict) -> bool:
    return options.get("tone", True) if key == "tone" else options.get("translate", False) if key == "translate" else True


def _title(name: str) -> str:
    return re.sub(r"[_\s]+", " ", Path(name).stem).strip()[:180] or "Untitled recording"


# ── create ───────────────────────────────────────────────────────────────


@router.post("", status_code=202)
def upload(file: UploadFile = File(...), title: str = Form(""), kind: str = Form("upload"), model: str = Form(config.DEFAULT_ASR),
           language: str = Form("auto"), speakers: int | None = Form(None), noise: str = Form("auto"), tone: bool = Form(True),
           translate: bool = Form(False), consent: bool = Form(False), user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not consent:
        raise HTTPException(422, CONSENT_NEEDED)
    try:
        opts = Options(model=model, language=language, speakers=speakers, noise=noise, tone=tone, translate=translate).checked()
    except ValueError as exc:
        raise HTTPException(422, "One of the processing options is not valid.") from exc
    name = Path(file.filename or "recording").name
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise HTTPException(415, f"{ext or 'This kind of file'} is not supported. Use MP3, WAV, M4A, FLAC, OGG, WebM or MP4.")
    r = Recording(id=new_id(), user_id=user.id, title=(title.strip() or _title(name))[:200], source=name[:500],
                  kind="mic" if kind == "mic" else "upload", options=opts, consent_at=now())
    d = folder(r.id)
    d.mkdir(parents=True)
    limit, size = config.MAX_UPLOAD_MB * 1024 * 1024, 0
    try:
        with open(d / f"upload{ext}", "wb") as out:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"The file is larger than the {config.MAX_UPLOAD_MB} MB limit.")
                out.write(chunk)
        if not size:
            raise HTTPException(422, "The file is empty.")
        db.add(r)
        log(db, user.id, "Uploaded" if r.kind == "upload" else "Recorded", r.title)
        db.commit()
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    worker.notify()
    return card(r, [])


@router.post("/link", status_code=202)
def from_link(body: LinkRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not config.ALLOW_LINKS:
        raise HTTPException(403, "Importing from links is turned off on this server.")
    if not body.consent:
        raise HTTPException(422, CONSENT_NEEDED)
    url = check_link(body.url)
    opts = Options(**body.model_dump(exclude={"url", "title", "consent"})).checked()
    r = Recording(id=new_id(), user_id=user.id, title=(body.title or "").strip() or url[:180], source=url[:500], kind="link", consent_at=now(),
                  options={**opts, "title_set": bool(body.title)})
    db.add(r)
    log(db, user.id, "Imported a link", url)
    db.commit()
    worker.notify()
    return card(r, [])


@router.post("/demo", status_code=202)
def demo(body: DemoRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The bundled three-person meeting, with synthetic voices, processed for real by the same pipeline."""
    from routes.voices import add_sample, by_name
    if body.voices:
        for name in ("Ananya", "Rohan"):
            if not by_name(db, user, name):
                p = Profile(user_id=user.id, name=name)
                db.add(p)
                db.flush()
                add_sample(db, p, config.DEMO_DIR / f"voice-{name.lower()}.mp3", "Sample voice (synthetic)")
    model = (user.settings or {}).get("model", config.DEFAULT_ASR)
    r = Recording(id=new_id(), user_id=user.id, title="Project review (sample)", source="sample meeting", kind="demo",
                  options=Options(model=model, language="en").model_dump())
    d = folder(r.id)
    d.mkdir(parents=True)
    shutil.copy(config.DEMO_DIR / "project-review.mp3", d / "upload.mp3")
    db.add(r)
    log(db, user.id, "Added the sample meeting")
    db.commit()
    worker.notify()
    return card(r, [])


@router.get("/demo/reference")
def demo_reference(user: User = Depends(current_user)):
    return {"text": (config.DEMO_DIR / "reference.txt").read_text("utf-8"), "rttm": (config.DEMO_DIR / "reference.rttm").read_text("utf-8")}


# ── read ─────────────────────────────────────────────────────────────────


@router.get("")
def listing(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Recording).filter_by(user_id=user.id).order_by(Recording.created_at.desc()).all()
    counts = dict(db.query(Segment.recording_id, func.count()).join(Recording).filter(Recording.user_id == user.id).group_by(Segment.recording_id).all())
    people: dict[str, list[Speaker]] = {}
    for s in db.query(Speaker).join(Recording).filter(Recording.user_id == user.id).order_by(Speaker.idx):
        people.setdefault(s.recording_id, []).append(s)
    return [card(r, people.get(r.id, []), counts.get(r.id, 0)) for r in rows]


@router.get("/{rec_id}")
def detail(rec_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return full(owned(rec_id, user, db))


@router.get("/{rec_id}/status")
def status(rec_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned(rec_id, user, db)
    ahead = 0
    if r.status == "queued":
        ahead = db.query(Recording).filter(Recording.status.in_(["queued", "running"]), Recording.created_at < r.created_at).count()
    return {**card(r, []), "stages": r.stages, "ahead": ahead,
            "stage_list": [{"key": k, "label": label} for k, label, _ in STAGES if _runs(k, r.options or {})]}


@router.get("/{rec_id}/audio")
def audio(rec_id: str, request: Request, clean: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    owned(rec_id, user, db)
    path = folder(rec_id) / ("clean.m4a.sf" if clean else "play.m4a.sf")
    if not path.exists():
        raise HTTPException(404, "The audio is not ready yet.")
    f = SealedFile(path)
    start, end, code = 0, f.size - 1, 200
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", "").strip())
    if m and (m[1] or m[2]):
        if m[1]:
            start, end = int(m[1]), min(int(m[2]), f.size - 1) if m[2] else f.size - 1
        else:
            start = max(0, f.size - int(m[2]))
        if start >= f.size or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{f.size}"})
        code = 206
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "Cache-Control": "private, no-store"}
    if code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{f.size}"
    return StreamingResponse(f.stream(start, end), code, headers, media_type="audio/mp4")


@router.get("/{rec_id}/export/{fmt}")
def export(rec_id: str, fmt: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if fmt not in ex.FORMATS:
        raise HTTPException(404, f"Unknown format. Use one of: {', '.join(ex.FORMATS)}.")
    r = finished(rec_id, user, db)
    data = ex.export(full(r), fmt)
    log(db, user.id, "Exported", f"{r.title} as {fmt.upper()}")
    db.commit()
    from urllib.parse import quote
    name = ex.filename(r.title, fmt)
    ascii_name = name.encode("ascii", "ignore").decode().strip(" .") or f"transcript.{fmt}"
    if "." not in ascii_name:
        ascii_name = f"transcript.{fmt}"
    return Response(data, media_type=ex.FORMATS[fmt][0], headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"})


# ── change ───────────────────────────────────────────────────────────────


@router.patch("/{rec_id}")
def rename(rec_id: str, body: RecordingPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned(rec_id, user, db)
    r.title = body.title.strip() or r.title
    r.options = {**(r.options or {}), "title_set": True}
    db.commit()
    return {"title": r.title}


@router.delete("/{rec_id}", status_code=204)
def delete(rec_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned(rec_id, user, db)
    if r.status == "running":
        worker.cancel(r.id)
    log(db, user.id, "Deleted", r.title)
    db.delete(r)
    db.commit()
    index.refresh(rec_id)
    remove_files(rec_id)
    return Response(status_code=204)


@router.post("/{rec_id}/cancel")
def cancel(rec_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned(rec_id, user, db)
    if r.status == "queued":
        r.status, r.error = "failed", "Processing was stopped."
        db.commit()
    elif r.status == "running":
        worker.cancel(r.id)
    return {"ok": True}


@router.post("/{rec_id}/process", status_code=202)
def process_again(rec_id: str, body: ProcessRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned(rec_id, user, db)
    if r.status in ("queued", "running"):
        raise HTTPException(409, "This recording is already being processed.")
    if r.kind != "demo" and not r.consent_at:          # added before consent was asked for
        if not body.consent:
            raise HTTPException(422, CONSENT_NEEDED)
        r.consent_at = now()
    old, new = r.options or {}, Options(**body.model_dump(exclude={"consent"})).checked()
    d = folder(r.id)
    # Work that the changed options cannot affect is kept from a failed run.
    if old.get("speakers") != new["speakers"]:
        (d / "speakers.ckpt").unlink(missing_ok=True)
        (d / "words.ckpt").unlink(missing_ok=True)
    if any(old.get(k) != new[k] for k in ("model", "language", "noise")):
        (d / "words.ckpt").unlink(missing_ok=True)
    asr_key(new["model"])
    r.options = {**new, "title_set": True}
    r.status, r.stage, r.progress, r.error, r.finished_at = "queued", "", 0.0, None, None
    log(db, user.id, "Processed again", r.title)
    db.commit()
    worker.notify()
    return card(r, [])


@router.patch("/{rec_id}/speakers/{speaker_id}")
def edit_speaker(rec_id: str, speaker_id: str, body: SpeakerPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = finished(rec_id, user, db)
    s = speaker_of(r, speaker_id, db)
    if body.reject:                                   # "this is not Rohan"
        s.profile_id, s.profile_name, s.score, s.state = None, None, None, "unknown"
        s.name = f"Speaker {[x.id for x in r.speakers].index(s.id) + 1}"
    elif body.profile_id:
        p = db.get(Profile, body.profile_id)
        if not p or p.user_id != user.id:
            raise HTTPException(404, "This voice is not registered.")
        s.name, s.profile_id, s.profile_name, s.state = p.name, p.id, p.name, "manual"
    elif body.name:
        s.name, s.state = body.name.strip() or s.name, "manual"
    db.commit()
    return full(r)


@router.post("/{rec_id}/speakers", status_code=201)
def add_speaker(rec_id: str, body: SpeakerPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = finished(rec_id, user, db)
    idx = max((s.idx for s in r.speakers), default=-1) + 1
    s = Speaker(recording_id=r.id, idx=idx, name=(body.name or f"Speaker {len(r.speakers) + 1}").strip(), state="manual")
    db.add(s)
    db.commit()
    db.refresh(r)
    return {"id": s.id, "recording": full(r)}


@router.post("/{rec_id}/speakers/merge")
def merge(rec_id: str, body: Merge, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = finished(rec_id, user, db)
    a, b = speaker_of(r, body.source, db), speaker_of(r, body.target, db)
    if a.id == b.id:
        raise HTTPException(422, "Choose two different speakers.")
    if a.voiceprint and b.voiceprint:
        weight = {x: sum(t[1] - t[0] for t in r.turns if t[2] == x) or 0.1 for x in (a.idx, b.idx)}
        v = open_vector(a.voiceprint) * weight[a.idx] + open_vector(b.voiceprint) * weight[b.idx]
        b.voiceprint = seal_vector(v / ((v @ v) ** 0.5 + 1e-9))
    db.query(Segment).filter_by(recording_id=r.id, speaker_id=a.id).update({"speaker_id": b.id})
    r.turns = [[t[0], t[1], b.idx if t[2] == a.idx else t[2]] for t in r.turns]
    db.flush()
    db.expire(r)
    db.delete(a)
    log(db, user.id, "Merged speakers", f"{a.name} into {b.name}")
    db.commit()
    db.expire_all()
    return full(owned(rec_id, user, db))


@router.post("/{rec_id}/speakers/{speaker_id}/enroll", status_code=201)
def enroll(rec_id: str, speaker_id: str, body: Enroll, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Register a voice straight from a recording. The person has to have agreed."""
    from routes.voices import by_name
    r = finished(rec_id, user, db)
    s = speaker_of(r, speaker_id, db)
    if not body.consent:
        raise HTTPException(422, "Confirm that this person agreed to have their voice registered.")
    seconds = sum(t[1] - t[0] for t in r.turns if t[2] == s.idx)
    if not s.voiceprint or seconds < 5:
        raise HTTPException(422, "This speaker does not have enough clear speech. At least 5 seconds are needed.")
    name = body.name.strip()
    p = by_name(db, user, name)
    if not p:
        p = Profile(user_id=user.id, name=name)
        db.add(p)
        db.flush()
    db.add(Sample(profile_id=p.id, voiceprint=seal_vector(open_vector(s.voiceprint)), seconds=round(seconds, 1),
                  snr=(r.audio or {}).get("snr", 0.0), source=f"From “{r.title}”"[:200]))
    s.name, s.profile_id, s.profile_name, s.state = p.name, p.id, p.name, "manual"
    log(db, user.id, "Registered a voice", p.name)
    db.commit()
    return full(r)


def segment_of(r: Recording, seg_id: str, db: Session) -> Segment:
    s = db.get(Segment, seg_id)
    if not s or s.recording_id != r.id:
        raise HTTPException(404, "This sentence is not part of the recording.")
    return s


@router.patch("/{rec_id}/segments/{seg_id}")
def edit_segment(rec_id: str, seg_id: str, body: SegmentPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = finished(rec_id, user, db)
    s = segment_of(r, seg_id, db)
    if body.text is not None:
        text = re.sub(r"\s+", " ", body.text).strip()
        if text and text != s.text:
            s.words = _retime(s.words, text, s.start, s.end)
            s.text, s.edited = text, True
    if body.speaker_id:
        old, new = speaker_of(r, s.speaker_id, db), speaker_of(r, body.speaker_id, db)
        if old.id != new.id:
            s.speaker_id = new.id
            r.turns = move_turns(r.turns, s.start, s.end, old.idx, new.idx)
    if body.starred is not None:
        s.starred = body.starred
    if body.note is not None:
        s.note = body.note.strip() or None
    db.commit()
    if body.text is not None:
        index.refresh(r.id)
    db.expire(r, ["segments"])
    return full(r)


def _retime(words: list, text: str, start: float, end: float) -> list:
    """Keep the timing of words that survive an edit, and spread new words over the gap they fill."""
    from difflib import SequenceMatcher
    new = text.split()
    old = [w[0] for w in words]
    out: list = []
    for op, a, b, c, d in SequenceMatcher(None, [w.lower() for w in old], [w.lower() for w in new], autojunk=False).get_opcodes():
        if op == "equal":
            out += [[new[c + i], *words[a + i][1:]] for i in range(b - a)]
        elif d > c:
            lo = words[a][1] if a < b else out[-1][2] if out else start
            hi = words[b - 1][2] if a < b else words[a][1] if a < len(words) else end
            hi = max(hi, lo + 0.05 * (d - c))
            step = (hi - lo) / (d - c)
            out += [[new[c + i], round(lo + i * step, 3), round(lo + (i + 1) * step, 3), 1.0] for i in range(d - c)]
    return out


@router.post("/{rec_id}/segments/{seg_id}/split")
def split_segment(rec_id: str, seg_id: str, body: Split, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cut a sentence in two before the given word, for when the speaker changed in the middle."""
    r = finished(rec_id, user, db)
    s = segment_of(r, seg_id, db)
    if body.word >= len(s.words):
        raise HTTPException(422, "Choose a word inside the sentence.")
    left, right = s.words[: body.word], s.words[body.word:]
    joiner = "" if (r.language in {"zh", "ja", "th"} and not s.edited) else " "
    mean = lambda ws: round(sum(w[3] for w in ws) / len(ws), 4)
    old = speaker_of(r, s.speaker_id, db)
    new = speaker_of(r, body.speaker_id, db) if body.speaker_id else old
    if new.id != old.id:
        r.turns = move_turns(r.turns, right[0][1] + 0.15, s.end, old.idx, new.idx)
    db.add(Segment(recording_id=r.id, speaker_id=new.id,
                   start=right[0][1], end=max(s.end, right[-1][2]), text=joiner.join(w[0] for w in right), words=right, confidence=mean(right),
                   overlap=s.overlap, tone=s.tone, tone_score=s.tone_score, edited=s.edited))
    s.words, s.text, s.end, s.confidence, s.translation = left, joiner.join(w[0] for w in left), left[-1][2], mean(left), None
    db.commit()
    index.refresh(r.id)
    db.expire(r, ["segments"])
    return full(r)


@router.post("/{rec_id}/evaluate")
def evaluate(rec_id: str, body: Evaluation, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Score this transcript against a correct one: WER for the words, DER for the speakers."""
    r = finished(rec_id, user, db)
    out: dict = {}
    try:
        if body.text and body.text.strip():
            hyp = " ".join(s.text for s in r.segments)
            if len(body.text.split()) * len(hyp.split()) > 60_000_000:
                raise ValueError("The reference is too long to compare. Use up to about 7,000 words at a time.")
            out["words"] = word_error_rate(body.text, hyp)
        if body.rttm and body.rttm.strip():
            names = {s.idx: s.name for s in r.speakers}
            hyp_turns = [{"start": t[0], "end": t[1], "speaker": names.get(t[2], str(t[2]))} for t in r.turns]
            out["speakers"] = diarization_error_rate(parse_rttm(body.rttm), hyp_turns, body.collar)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not out:
        raise HTTPException(422, "Paste a correct transcript, an RTTM file, or both.")
    return out
