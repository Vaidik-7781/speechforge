"""What people said, wrote or were called must never reach the disk in the clear."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import config
from db import DB_FILE, Recording, Segment, SessionLocal

BACKEND = Path(__file__).resolve().parent.parent


def on_disk(folder: Path) -> bytes:
    return b"".join(f.read_bytes() for f in sorted(folder.rglob("*")) if f.is_file())


def test_nothing_readable_on_disk(client):
    uid = client.get("/api/auth/me").json()["id"]
    from db import Speaker, log
    with SessionLocal() as db:
        r = Recording(user_id=uid, title="Zanzibar budget", source="https://zanzibar.example/a", status="done", duration=3, turns=[[0, 3, 0]], options={}, audio={})
        db.add(r)
        db.flush()
        sp = Speaker(recording_id=r.id, idx=0, name="Zanzibar Person", state="manual")
        db.add(sp)
        db.flush()
        db.add(Segment(recording_id=r.id, speaker_id=sp.id, start=0, end=3, text="the zanzibar password", words=[["zanzibar", 0, 1, 0.9]], translation="zanzibar eng", note="zanzibar note"))
        log(db, uid, "Uploaded", "Zanzibar budget")
        db.commit()
        rid = r.id
    from search import index
    index.refresh(rid)
    assert client.get("/api/search", params={"q": "zanzibar"}).json()["total"] == 1
    assert client.get(f"/api/recordings/{rid}").json()["segments"][0]["note"] == "zanzibar note"
    assert b"zanzibar" not in on_disk(config.DATA_DIR).lower()
    client.delete(f"/api/recordings/{rid}")


def test_sealed_text_cannot_be_changed_or_moved():
    from crypto import open_text, seal_text
    blob = seal_text("नमस्ते", "segments.text")
    assert open_text(blob, "segments.text") == "नमस्ते" and blob != seal_text("नमस्ते", "segments.text")
    with pytest.raises(ValueError):
        open_text(blob, "segments.note")
    with pytest.raises(ValueError):
        open_text(blob[:-1] + bytes([blob[-1] ^ 1]), "segments.text")


OLD = """
CREATE TABLE users (id VARCHAR(16) PRIMARY KEY, name VARCHAR(80) NOT NULL, email VARCHAR(200) NOT NULL, password VARCHAR(200) NOT NULL, created_at DATETIME NOT NULL, settings JSON NOT NULL);
CREATE TABLE recordings (id VARCHAR(16) PRIMARY KEY, user_id VARCHAR(16) NOT NULL REFERENCES users(id) ON DELETE CASCADE, title VARCHAR(200) NOT NULL, source VARCHAR(500) NOT NULL,
 kind VARCHAR(10) NOT NULL, status VARCHAR(10) NOT NULL, stage VARCHAR(20) NOT NULL, progress FLOAT NOT NULL, stages JSON NOT NULL, error TEXT, options JSON NOT NULL, language VARCHAR(8),
 language_prob FLOAT NOT NULL, duration FLOAT NOT NULL, audio JSON NOT NULL, peaks JSON NOT NULL, turns JSON NOT NULL, created_at DATETIME NOT NULL, finished_at DATETIME);
CREATE TABLE profiles (id VARCHAR(16) PRIMARY KEY, user_id VARCHAR(16) NOT NULL, name VARCHAR(80) NOT NULL, consent_at DATETIME NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE samples (id VARCHAR(16) PRIMARY KEY, profile_id VARCHAR(16) NOT NULL, voiceprint BLOB NOT NULL, seconds FLOAT NOT NULL, snr FLOAT NOT NULL, source VARCHAR(200) NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE speakers (id VARCHAR(16) PRIMARY KEY, recording_id VARCHAR(16) NOT NULL REFERENCES recordings(id) ON DELETE CASCADE, idx INTEGER NOT NULL, name VARCHAR(80) NOT NULL,
 state VARCHAR(10) NOT NULL, profile_id VARCHAR(16), profile_name VARCHAR(80), score FLOAT, voiceprint BLOB);
CREATE TABLE segments (id VARCHAR(16) PRIMARY KEY, recording_id VARCHAR(16) NOT NULL REFERENCES recordings(id) ON DELETE CASCADE, speaker_id VARCHAR(16) NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
 start FLOAT NOT NULL, "end" FLOAT NOT NULL, text TEXT NOT NULL, words JSON NOT NULL, confidence FLOAT NOT NULL, overlap BOOLEAN NOT NULL, tone VARCHAR(12), tone_score FLOAT, translation TEXT,
 edited BOOLEAN NOT NULL, starred BOOLEAN NOT NULL, note TEXT);
CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id VARCHAR(16) NOT NULL, action VARCHAR(40) NOT NULL, detail VARCHAR(300) NOT NULL, at DATETIME NOT NULL);
CREATE VIRTUAL TABLE segments_fts USING fts5(text, translation, content='segments', content_rowid='rowid');
CREATE TRIGGER segments_ai AFTER INSERT ON segments BEGIN INSERT INTO segments_fts(rowid,text,translation) VALUES (new.rowid,new.text,new.translation); END;
CREATE TRIGGER segments_ad AFTER DELETE ON segments BEGIN INSERT INTO segments_fts(segments_fts,rowid,text,translation) VALUES ('delete',old.rowid,old.text,old.translation); END;
CREATE TRIGGER segments_au AFTER UPDATE OF text, translation ON segments BEGIN INSERT INTO segments_fts(segments_fts,rowid,text,translation) VALUES ('delete',old.rowid,old.text,old.translation);
 INSERT INTO segments_fts(rowid,text,translation) VALUES (new.rowid,new.text,new.translation); END;
INSERT INTO users VALUES ('u','Old User','old@example.com','x','2026-01-01 00:00:00','{}');
INSERT INTO recordings VALUES ('r','u','Quagga lecture','2024','upload','done','',1,'[]',NULL,'{}','en',1,5,'{}','[]','[[0,5,0]]','2026-01-01 00:00:00',NULL);
INSERT INTO speakers VALUES ('s','r',0,'Prof Quagga','unknown',NULL,NULL,NULL,NULL);
INSERT INTO segments VALUES ('a','r','s',0,5,'the quagga is extinct','[["quagga",0.5,1.0,0.9]]',0.9,0,NULL,NULL,NULL,0,1,'quagga note');
INSERT INTO activity(user_id,action,detail,at) VALUES ('u','Uploaded','Quagga lecture','2026-01-01 00:00:00');
"""

READ = """
import json, sys
from db import init_db, SessionLocal, Recording, Activity
from search import index
init_db()
with SessionLocal() as db:
    r = db.get(Recording, 'r')
    s = r.segments[0]
    print(json.dumps([r.title, r.source, r.consent_at, r.speakers[0].name, s.text, s.words, s.note, s.starred, db.query(Activity).one().detail, len(index.find('u', 'quagga'))]))
"""


def start(folder, code=READ, **env):
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "DATA_DIR": str(folder), "LOG_LEVEL": "ERROR", **env})


def test_old_database_is_encrypted_in_place(tmp_path):
    db = sqlite3.connect(tmp_path / "speechforge.db")
    db.executescript(OLD)
    db.close()
    assert b"quagga" in on_disk(tmp_path).lower()
    want = ["Quagga lecture", "2024", None, "Prof Quagga", "the quagga is extinct", [["quagga", 0.5, 1.0, 0.9]], "quagga note", True, "Quagga lecture", 1]
    for _ in range(2):                    # the second start must change nothing
        r = start(tmp_path)
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout) == want
        assert b"quagga" not in on_disk(tmp_path).lower()


def test_failed_upgrade_changes_nothing(tmp_path):
    db = sqlite3.connect(tmp_path / "speechforge.db")
    db.executescript(OLD)
    db.close()
    broken = "import db\nreal = db.seal_text\ndef boom(t, f):\n    if f == 'speakers.name': raise OSError('disk')\n    return real(t, f)\ndb.seal_text = boom\ndb.init_db()"
    assert start(tmp_path, broken).returncode != 0
    db = sqlite3.connect(tmp_path / "speechforge.db")
    assert db.execute("SELECT title, (SELECT text FROM segments), (SELECT count(*) FROM segments_fts WHERE segments_fts MATCH 'quagga') FROM recordings").fetchone() == (
        "Quagga lecture", "the quagga is extinct", 1)
    db.close()
    assert start(tmp_path).returncode == 0


def test_wrong_key_is_refused_with_an_explanation(tmp_path):
    ok = "from db import init_db; init_db()"
    assert start(tmp_path, ok, SECRET_KEY="first").returncode == 0
    r = start(tmp_path, ok, SECRET_KEY="second")
    assert r.returncode != 0 and "encryption key does not match" in r.stderr
    assert start(tmp_path, ok, SECRET_KEY="first").returncode == 0


def test_database_file_is_the_one_in_the_data_folder():
    assert DB_FILE.parent == config.DATA_DIR
