"""The API without models: accounts, permissions, validation and editing."""

import time

import pytest
from fastapi.testclient import TestClient

from db import Recording, Segment, SessionLocal, Speaker
from pipeline.acquire import check_link
from routes.library import fts_query
from search import index
from utils.errors import AcquisitionError


@pytest.fixture()
def rec(client):
    uid = client.get("/api/auth/me").json()["id"]
    with SessionLocal() as db:
        r = Recording(user_id=uid, title="Class notes", status="done", duration=12.0, language="en", turns=[[0, 5, 0], [5, 12, 1]], peaks=[1, 2], options={}, audio={})
        db.add(r)
        db.flush()
        a, b = Speaker(recording_id=r.id, idx=0, name="Speaker 1"), Speaker(recording_id=r.id, idx=1, name="Speaker 2")
        db.add_all([a, b])
        db.flush()
        words = lambda t, s: [[w, s + i * 0.5, s + i * 0.5 + 0.4, 0.9] for i, w in enumerate(t.split())]
        for sp, s, e, t in [(a, 0, 4, "Photosynthesis happens inside the leaf"), (b, 5, 11, "नमस्ते हिंदी में बात करेंगे"), (b, 11, 12, "Running tests")]:
            db.add(Segment(recording_id=r.id, speaker_id=sp.id, start=s, end=e, text=t, words=words(t, s), confidence=0.9))
        db.commit()
        rid = r.id
    index.refresh(rid)
    yield client.get(f"/api/recordings/{rid}").json()
    client.delete(f"/api/recordings/{rid}")


def test_health_and_config(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert any(x["code"] == "hi" for x in client.get("/api/config").json()["languages"])


def test_everything_private_needs_sign_in(app):
    c = TestClient(app)
    for m, p in [("get", "/api/recordings"), ("get", "/api/voices"), ("get", "/api/search?q=a"), ("get", "/api/models"), ("get", "/api/stats"), ("post", "/api/recordings/demo")]:
        assert getattr(c, m)(p).status_code == 401, p


def test_registration_rules(app):
    c = TestClient(app)
    ok = {"name": "A", "email": "Rules@Example.com", "password": "long enough"}
    assert c.post("/api/auth/register", json={**ok, "password": "short"}).status_code == 422
    assert "valid email" in c.post("/api/auth/register", json={**ok, "email": "nope"}).json()["detail"]
    r = c.post("/api/auth/register", json=ok)
    assert r.status_code == 201 and r.json()["user"]["email"] == "rules@example.com"
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    assert c.post("/api/auth/register", json=ok).status_code == 409
    token = r.json()["token"]
    assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    c.post("/api/auth/logout")
    assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_password_guessing_is_slowed(app):
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": "victim@example.com", "password": str(i)}).status_code for i in range(10)]
    assert codes[:8] == [401] * 8 and codes[-1] == 429


def test_strangers_cannot_touch_a_recording(stranger, rec):
    base = f"/api/recordings/{rec['id']}"
    calls = [stranger.get(base), stranger.get(base + "/audio"), stranger.get(base + "/export/txt"), stranger.get(base + "/status"), stranger.delete(base),
             stranger.patch(base, json={"title": "mine"}), stranger.patch(f"{base}/segments/{rec['segments'][0]['id']}", json={"text": "x"}),
             stranger.post(base + "/evaluate", json={"text": "x"}), stranger.post(base + "/process", json={})]
    assert [r.status_code for r in calls] == [404] * len(calls)
    assert stranger.get("/api/search?q=photosynthesis").json()["total"] == 0


def test_search_stems_prefixes_phrases_and_hindi(client, rec):
    n = lambda q: client.get("/api/search", params={"q": q}).json()["total"]
    assert n("photosyn") == 1 and n("run") == 1 and n("leaves") == 0
    assert n("हिंदी") == 1 and n('"inside the leaf"') == 1 and n('"leaf inside"') == 0
    assert n('" OR 1=1 --') == 0 and n("(((") == 0 and n("NEAR(") == 0
    assert client.get("/api/search", params={"speaker": "speaker 2"}).json()["total"] == 2


def test_fts_query_is_always_safe():
    assert fts_query('hello wor') == '"hello" "wor"*'
    assert fts_query('"exact phrase"') == '"exact phrase"'
    assert fts_query('*:^"-') == ""


def test_edit_text_keeps_word_times(client, rec):
    s = rec["segments"][0]
    r = client.patch(f"/api/recordings/{rec['id']}/segments/{s['id']}", json={"text": "Photosynthesis happens deep inside a leaf"}).json()
    new = r["segments"][0]
    assert new["edited"] and [w[0] for w in new["words"]] == "Photosynthesis happens deep inside a leaf".split()
    assert new["words"][0][1:3] == s["words"][0][1:3] and new["words"][-1][1:3] == s["words"][-1][1:3]
    assert all(a[1] <= b[1] for a, b in zip(new["words"], new["words"][1:]))
    assert client.get("/api/search", params={"q": "deep"}).json()["total"] == 1


def test_reassign_updates_timeline_and_stats(client, rec):
    a, b = rec["speakers"]
    r = client.patch(f"/api/recordings/{rec['id']}/segments/{rec['segments'][0]['id']}", json={"speaker_id": b["id"]}).json()
    assert r["segments"][0]["speaker"] == "Speaker 2"
    assert sum(t[1] - t[0] for t in r["turns"] if t[2] == 1) > 10
    share = {s["speaker_id"]: s["share"] for s in r["insights"]["stats"]["speakers"]}
    assert share[a["id"]] == 0


def test_split_merge_rename_star_note(client, rec):
    base = f"/api/recordings/{rec['id']}"
    a, b = rec["speakers"]
    sid = rec["segments"][0]["id"]
    r = client.post(f"{base}/segments/{sid}/split", json={"word": 2, "speaker_id": b["id"]}).json()
    assert [s["text"] for s in r["segments"][:2]] == ["Photosynthesis happens", "inside the leaf"] and r["segments"][1]["speaker"] == "Speaker 2"
    assert client.post(f"{base}/segments/{sid}/split", json={"word": 50}).status_code == 422
    r = client.patch(f"{base}/segments/{sid}", json={"starred": True, "note": " check "}).json()
    assert r["segments"][0]["starred"] and r["segments"][0]["note"] == "check"
    r = client.patch(f"{base}/speakers/{b['id']}", json={"name": "Meera"}).json()
    assert r["speakers"][1]["name"] == "Meera" and r["speakers"][1]["state"] == "manual"
    r = client.post(f"{base}/speakers/merge", json={"source": a["id"], "target": b["id"]}).json()
    assert len(r["speakers"]) == 1 and {s["speaker"] for s in r["segments"]} == {"Meera"} and {t[2] for t in r["turns"]} == {1}
    assert client.post(f"{base}/speakers/merge", json={"source": b["id"], "target": b["id"]}).status_code == 422


def test_evaluate(client, rec):
    base = f"/api/recordings/{rec['id']}/evaluate"
    text = " ".join(s["text"] for s in rec["segments"])
    r = client.post(base, json={"text": text, "rttm": "SPEAKER x 1 0 5 <NA> <NA> A <NA> <NA>\nSPEAKER x 1 5 7 <NA> <NA> B <NA> <NA>"}).json()
    assert r["words"]["wer"] == 0 and r["speakers"]["der"] == 0
    assert client.post(base, json={}).status_code == 422
    assert client.post(base, json={"rttm": "garbage"}).status_code == 422


def test_export_headers_with_unicode_title(client, rec):
    client.patch(f"/api/recordings/{rec['id']}", json={"title": "कक्षा नोट्स"})
    r = client.get(f"/api/recordings/{rec['id']}/export/txt")
    assert r.status_code == 200 and "filename*=UTF-8''" in r.headers["content-disposition"]
    assert client.get(f"/api/recordings/{rec['id']}/export/exe").status_code == 404


def test_upload_is_validated(client):
    up = lambda name, data=b"x", **f: client.post("/api/recordings", files={"file": (name, data)}, data={"consent": "true", **f})
    assert up("virus.exe").status_code == 415
    assert up("empty.mp3", b"").status_code == 422
    assert up("a.mp3", model="huge").status_code == 422
    assert up("a.mp3", language="xx").status_code == 422
    assert up("a.mp3", speakers="99").status_code == 422


def test_broken_file_fails_with_a_clear_message(client):
    r = client.post("/api/recordings", files={"file": ("../../broken.mp3", b"this is not audio" * 100)}, data={"consent": "true"}).json()
    assert r["title"] == "broken"
    for _ in range(60):
        s = client.get(f"/api/recordings/{r['id']}/status").json()
        if s["status"] == "failed":
            break
        time.sleep(0.25)
    assert s["status"] == "failed" and "audio" in s["error"]
    assert client.delete(f"/api/recordings/{r['id']}").status_code == 204


def test_voices_need_consent_and_a_name(client):
    f = {"file": ("a.wav", b"x")}
    r = client.post("/api/voices", data={"name": "Asha"}, files=f)
    assert r.status_code == 422 and "agreed" in r.json()["detail"]
    assert client.post("/api/voices", data={"name": "  ", "consent": "true"}, files=f).status_code == 422


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/a.mp3", "http://127.0.0.1/a.mp3", "http://localhost:8000/x", "http://169.254.169.254/latest",
                                 "http://[::1]/a", "http://10.0.0.8/a.mp3", "not a link", "--exec=ls"])
def test_links_cannot_reach_the_private_network(url):
    with pytest.raises(AcquisitionError):
        check_link(url)


def test_settings_password_and_account_deletion(app):
    from tests.conftest import account
    c = account(app, "leaving@example.com")
    s = c.patch("/api/auth/me", json={"settings": {"theme": "dark", "keep_days": 30}}).json()["settings"]
    assert s["theme"] == "dark" and s["keep_days"] == 30 and s["model"]
    assert c.patch("/api/auth/me", json={"settings": {"model": "nope"}}).status_code == 422
    assert c.post("/api/auth/me/password", json={"current": "wrong", "new": "another one"}).status_code == 400
    assert c.post("/api/auth/me/password", json={"current": "correct horse", "new": "another one"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/me/delete", json={"password": "wrong"}).status_code == 400
    assert c.post("/api/auth/me/delete", json={"password": "another one"}).status_code == 200
    assert c.post("/api/auth/login", json={"email": "leaving@example.com", "password": "another one"}).status_code == 401


def test_retention_removes_only_expired(client, rec):
    from datetime import timedelta

    from db import now
    from main import purge_expired
    with SessionLocal() as db:
        db.get(Recording, rec["id"]).created_at = now() - timedelta(days=40)
        db.commit()
    purge_expired()
    assert client.get(f"/api/recordings/{rec['id']}").status_code == 200
    client.patch("/api/auth/me", json={"settings": {"keep_days": 30}})
    purge_expired()
    client.patch("/api/auth/me", json={"settings": {"keep_days": 0}})
    assert client.get(f"/api/recordings/{rec['id']}").status_code == 404


def test_unknown_api_path_is_json_not_a_web_page(client):
    r = client.get("/api/nothing")
    assert r.status_code == 404 and r.json()["detail"]
    assert client.get("/../backend/config.py").text.count("DATA_DIR") == 0


def test_nothing_is_processed_without_consent(client):
    before = len(client.get("/api/recordings").json())
    for r in (client.post("/api/recordings", files={"file": ("a.mp3", b"x")}),
              client.post("/api/recordings", files={"file": ("a.mp3", b"x")}, data={"consent": "false"}),
              client.post("/api/recordings/link", json={"url": "https://example.com/a.mp3"})):
        assert r.status_code == 422 and "agreed" in r.json()["detail"]
    assert len(client.get("/api/recordings").json()) == before


def test_old_recording_needs_consent_before_it_is_processed_again(client, rec):
    url = f"/api/recordings/{rec['id']}/process"
    assert rec["consent_at"] is None
    assert "agreed" in client.post(url, json={}).json()["detail"]
    with SessionLocal() as db:
        db.get(Recording, rec["id"]).kind = "upload"
        db.commit()
    assert client.post(url, json={"consent": True}).status_code == 202
    assert client.get(f"/api/recordings/{rec['id']}/status").json()["consent_at"]


def test_search_follows_every_change(client, rec):
    n = lambda q: client.get("/api/search", params={"q": q}).json()["total"]
    base = f"/api/recordings/{rec['id']}"
    sid = rec["segments"][0]["id"]
    assert n("photosynthesis") == 1
    client.patch(f"{base}/segments/{sid}", json={"text": "Osmosis happens inside the leaf"})
    assert n("photosynthesis") == 0 and n("osmosis") == 1
    client.post(f"{base}/segments/{sid}/split", json={"word": 2})
    assert n("osmosis") == 1 and n("leaf") == 1 and n('"happens inside"') == 0
    client.patch(f"{base}/speakers/{rec['speakers'][0]['id']}", json={"name": "मीरा"})
    assert client.get("/api/search", params={"q": "osmosis", "speaker": "मीरा"}).json()["total"] == 1
    assert client.get("/api/search", params={"q": "osmosis", "speaker": "Speaker 2"}).json()["total"] == 0
    client.delete(base)
    assert n("osmosis") == 0
