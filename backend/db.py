"""SQLite storage. Whatever people said, wrote or were called is encrypted; times and settings are not."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from config import DATA_DIR
from crypto import SealedJSON, SealedText, open_text, seal_text
from utils.logger import get_logger

logger = get_logger(__name__)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    password: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)


class Login(Base):
    __tablename__ = "logins"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Recording(Base):
    __tablename__ = "recordings"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(SealedText("recordings.title"))
    source: Mapped[str] = mapped_column(SealedText("recordings.source"), default="")
    kind: Mapped[str] = mapped_column(String(10), default="upload")          # upload | mic | link | demo
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)  # queued | running | done | failed
    stage: Mapped[str] = mapped_column(String(20), default="")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    stages: Mapped[list] = mapped_column(JSON, default=list)                 # [{key, seconds}]
    error: Mapped[str | None] = mapped_column(SealedText("recordings.error"), nullable=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    language_prob: Mapped[float] = mapped_column(Float, default=0.0)
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    audio: Mapped[dict] = mapped_column(JSON, default=dict)                  # source format, SNR, what was applied
    peaks: Mapped[list] = mapped_column(JSON, default=list)
    turns: Mapped[list] = mapped_column(JSON, default=list)                  # raw diarization: [[start, end, speaker idx]]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)   # when somebody confirmed that everyone agreed
    speakers: Mapped[list["Speaker"]] = relationship(cascade="all, delete-orphan", order_by="Speaker.idx", passive_deletes=True)
    segments: Mapped[list["Segment"]] = relationship(cascade="all, delete-orphan", order_by="Segment.start", passive_deletes=True)


class Speaker(Base):
    __tablename__ = "speakers"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    recording_id: Mapped[str] = mapped_column(ForeignKey("recordings.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(SealedText("speakers.name"))
    state: Mapped[str] = mapped_column(String(10), default="unknown")        # matched | possible | unknown | manual
    profile_id: Mapped[str | None] = mapped_column(ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)
    profile_name: Mapped[str | None] = mapped_column(SealedText("speakers.profile_name"), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    voiceprint: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)   # encrypted


class Segment(Base):
    __tablename__ = "segments"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    recording_id: Mapped[str] = mapped_column(ForeignKey("recordings.id", ondelete="CASCADE"), index=True)
    speaker_id: Mapped[str] = mapped_column(ForeignKey("speakers.id", ondelete="CASCADE"))
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(SealedText("segments.text"))
    words: Mapped[list] = mapped_column(SealedJSON("segments.words"), default=list)                  # [[text, start, end, probability]]
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    overlap: Mapped[bool] = mapped_column(Boolean, default=False)
    tone: Mapped[str | None] = mapped_column(String(12), nullable=True)
    tone_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    translation: Mapped[str | None] = mapped_column(SealedText("segments.translation"), nullable=True)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(SealedText("segments.note"), nullable=True)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(SealedText("profiles.name"))
    consent_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    samples: Mapped[list["Sample"]] = relationship(cascade="all, delete-orphan", order_by="Sample.created_at", passive_deletes=True)


class Sample(Base):
    __tablename__ = "samples"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    voiceprint: Mapped[bytes] = mapped_column(LargeBinary)                   # encrypted
    seconds: Mapped[float] = mapped_column(Float)
    snr: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(SealedText("samples.source"), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Activity(Base):
    __tablename__ = "activity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(SealedText("activity.detail"), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Meta(Base):
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[bytes] = mapped_column(LargeBinary)


DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_FILE = DATA_DIR / "speechforge.db"
engine = create_engine(f"sqlite:///{DB_FILE}", connect_args={"check_same_thread": False, "timeout": 30})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _pragmas(conn, _):
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA secure_delete=ON")      # deleted transcripts are overwritten, not just unlinked
    cur.close()


SCHEMA = 1
SEALED = [(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns if isinstance(c.type, SealedText)]


def init_db() -> None:
    _upgrade()
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.exec_driver_sql(f"PRAGMA user_version = {SCHEMA}")
    with SessionLocal() as db:
        check = db.get(Meta, "key-check")
        if not check:
            db.add(Meta(key="key-check", value=seal_text("speechforge", "meta")))
            db.commit()
            return
        try:
            open_text(check.value, "meta")
        except ValueError as exc:
            raise RuntimeError("The encryption key does not match the stored data. Put back the SECRET_KEY (or the secret.key file) "
                               "that was used before, then start SpeechForge again.") from exc


def _upgrade() -> None:
    """Version 1: older databases stored text in the clear. Encrypt it in place, all or nothing."""
    if not DB_FILE.exists():
        return
    db = sqlite3.connect(DB_FILE, timeout=30, isolation_level=None)
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "recordings" not in tables or db.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA:
            return
        logger.info("Upgrading the database: encrypting transcripts, names and notes")
        db.execute("PRAGMA secure_delete=ON")           # overwrite the old plain text instead of only unlinking it
        db.execute("BEGIN IMMEDIATE")
        try:
            for name in ("segments_ai", "segments_ad", "segments_au"):
                db.execute(f"DROP TRIGGER IF EXISTS {name}")
            db.execute("DROP TABLE IF EXISTS segments_fts")       # the old search index was a plain copy of every sentence
            if "consent_at" not in {r[1] for r in db.execute("PRAGMA table_info(recordings)")}:
                db.execute("ALTER TABLE recordings ADD COLUMN consent_at DATETIME")
            for table, column in SEALED:
                rows = db.execute(f"SELECT rowid, {column} FROM {table} WHERE typeof({column}) = 'text'").fetchall()
                db.executemany(f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                               ((seal_text(value, f"{table}.{column}"), rowid) for rowid, value in rows))
            db.execute(f"PRAGMA user_version = {SCHEMA}")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        try:                                            # leave no old copies in the log or in free pages
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError as exc:
            logger.warning(f"The database was encrypted but not compacted: {exc}")
        logger.info("Upgrade finished")
    finally:
        db.close()


def log(db, user_id: str, action: str, detail: str = "") -> None:
    db.add(Activity(user_id=user_id, action=action, detail=detail[:300]))
