"""
Full-text search over encrypted transcripts.

An index is a copy of the text, so writing one to disk would undo the encryption. This index lives
only in memory. It is rebuilt from the encrypted sentences when the server starts, and updated for
one recording at a time whenever that recording changes.
"""

from __future__ import annotations

import sqlite3
import threading
import time

from db import Recording, Segment, SessionLocal
from utils.logger import get_logger

logger = get_logger(__name__)


class SearchIndex:
    def __init__(self):
        self._lock = threading.RLock()
        self._db: sqlite3.Connection | None = None

    def _open(self) -> sqlite3.Connection:
        """The index, built on first use. Call with the lock held."""
        if self._db is None:
            t0 = time.time()
            db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
            db.execute("PRAGMA temp_store=MEMORY")
            # Marks (M*) must count as letters, or Hindi and Tamil words break at every vowel sign.
            db.execute("""CREATE VIRTUAL TABLE sentences USING fts5(
                text, translation, segment_id UNINDEXED, recording_id UNINDEXED, user_id UNINDEXED,
                tokenize="porter unicode61 remove_diacritics 0 categories 'L* N* M* Co'")""")
            self._load(db)
            self._db = db
            n = db.execute("SELECT count(*) FROM sentences").fetchone()[0]
            logger.info(f"Search index ready: {n} sentences in {time.time() - t0:.1f}s")
        return self._db

    @staticmethod
    def _load(db: sqlite3.Connection, recording_id: str | None = None) -> None:
        with SessionLocal() as s:
            q = s.query(Segment.text, Segment.translation, Segment.id, Segment.recording_id, Recording.user_id).join(
                Recording, Recording.id == Segment.recording_id)
            if recording_id:
                q = q.filter(Segment.recording_id == recording_id)
            db.execute("BEGIN")
            try:
                if recording_id:
                    db.execute("DELETE FROM sentences WHERE recording_id = ?", (recording_id,))
                db.executemany("INSERT INTO sentences VALUES (?,?,?,?,?)", (tuple(row) for row in q.yield_per(1000)))
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def warm(self) -> None:
        with self._lock:
            self._open()

    def refresh(self, recording_id: str) -> None:
        """Call after committing any change to the sentences of a recording, including its deletion."""
        with self._lock:
            if self._db is not None:         # otherwise the first search will read the current state anyway
                self._load(self._db, recording_id)

    def find(self, user_id: str, match: str) -> list[tuple[str, str, float]]:
        """(sentence id, snippet, rank) for every hit, best first."""
        with self._lock:
            return self._open().execute(
                "SELECT segment_id, snippet(sentences, -1, char(2), char(3), '…', 32), bm25(sentences) AS rank "
                "FROM sentences WHERE sentences MATCH ? AND user_id = ? ORDER BY rank", (match, user_id)).fetchall()


index = SearchIndex()
