"""Search across every recording, and the numbers for the home page."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from db import Recording, Segment, Speaker, User
from search import index
from security import current_user, get_db

router = APIRouter(prefix="/api", tags=["library"])


def fts_query(q: str) -> str:
    """User text to a safe FTS5 expression: quoted phrases stay phrases, the last word matches as a prefix."""
    parts: list[str] = []
    for phrase, word in re.findall(r'"([^"]+)"|([^\s"]+)', q):
        tokens = re.findall(r"[^\W_][\w\u0900-\u0D7F]*", phrase or word)
        if tokens:
            parts.append('"' + " ".join(tokens) + '"')
    if parts and not q.rstrip().endswith('"'):
        parts[-1] += "*"
    return " ".join(parts)


@router.get("/search")
def search(q: str = Query("", max_length=200), speaker: str = Query("", max_length=80), limit: int = Query(60, ge=1, le=200),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    match = fts_query(q)
    if not match and not speaker:
        return {"total": 0, "results": []}
    recs = {r.id: r for r in db.query(Recording).filter_by(user_id=user.id)}
    people = {s.id: s for s in db.query(Speaker).join(Recording).filter(Recording.user_id == user.id)}
    # Names are encrypted with a fresh nonce each time, so they are compared here and not in SQL.
    wanted = {i for i, s in people.items() if not speaker or s.name.casefold() == speaker.casefold()}

    base = db.query(Segment.id, Segment.start, Segment.speaker_id, Segment.recording_id)
    if match:
        found = {sid: (snippet, rank) for sid, snippet, rank in index.find(user.id, match)}
        ids = list(found)
        rows = [r for i in range(0, len(ids), 500) for r in base.filter(Segment.id.in_(ids[i: i + 500]))]
        order = lambda r: (found[r.id][1], r.start)
    else:
        found = {}
        rows = base.join(Recording).filter(Recording.user_id == user.id).all()
        order = lambda r: (-recs[r.recording_id].created_at.timestamp(), r.start)
    hits = sorted((r for r in rows if r.speaker_id in wanted and r.recording_id in recs), key=order)
    shown = hits[:limit]
    plain = {} if match else dict(db.query(Segment.id, Segment.text).filter(Segment.id.in_([r.id for r in shown])).all())
    return {"total": len(hits), "results": [
        {"segment_id": r.id, "start": r.start, "snippet": found[r.id][0] if match else plain[r.id], "speaker": people[r.speaker_id].name,
         "speaker_idx": people[r.speaker_id].idx, "recording_id": r.recording_id, "title": recs[r.recording_id].title,
         "created_at": recs[r.recording_id].created_at.isoformat() + "Z"} for r in shown]}


@router.get("/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    one = lambda sql: db.execute(text(sql), {"u": user.id}).one()
    n, seconds = one("SELECT count(*), coalesce(sum(duration),0) FROM recordings WHERE user_id=:u AND status='done'")
    sentences = one("SELECT count(*) FROM segments s JOIN recordings r ON r.id=s.recording_id WHERE r.user_id=:u")[0]
    voices = one("SELECT count(*) FROM profiles WHERE user_id=:u")[0]
    names = sorted({x.name for x in db.query(Speaker).join(Recording).filter(Recording.user_id == user.id, Speaker.state.in_(["matched", "manual"]))},
                   key=str.casefold)
    return {"recordings": n, "seconds": round(seconds, 1), "sentences": sentences, "voices": voices, "speaker_names": names}
