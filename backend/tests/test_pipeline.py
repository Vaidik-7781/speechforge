"""The real thing, end to end, on the bundled sample. Skipped when the models are not installed."""

import time

import pytest

import config
from worker import store

needed = ["pyannote-segmentation-3.0", "wespeaker-resnet34-lm", "gtcrn", "sensevoice", f"whisper-{config.DEFAULT_ASR}"]
pytestmark = [pytest.mark.models, pytest.mark.skipif(not all(store.installed(k) for k in needed), reason="models are not installed")]


def wait(client, rid, minutes=15):
    for _ in range(minutes * 60):
        s = client.get(f"/api/recordings/{rid}/status").json()
        if s["status"] in ("done", "failed"):
            assert s["status"] == "done", s["error"]
            return client.get(f"/api/recordings/{rid}").json()
        time.sleep(1)
    raise AssertionError("timed out")


@pytest.fixture(scope="module")
def sample(client):
    return wait(client, client.post("/api/recordings/demo", json={"voices": True}).json()["id"])


def test_who_what_when(client, sample):
    ref = client.get("/api/recordings/demo/reference").json()
    r = client.post(f"/api/recordings/{sample['id']}/evaluate", json=ref).json()
    assert r["words"]["wer"] <= 0.03, r["words"]
    assert r["speakers"]["der"] <= 0.03, r["speakers"]
    assert r["speakers"]["found_speakers"] == 3


def test_registered_voices_matched_and_guest_left_unnamed(sample):
    assert [(s["name"], s["state"]) for s in sample["speakers"]] == [("Ananya", "matched"), ("Rohan", "matched"), ("Speaker 3", "unknown")]


def test_every_word_has_an_ordered_time(sample):
    words = [w for s in sample["segments"] for w in s["words"]]
    assert len(words) > 240
    assert all(w[1] < w[2] for w in words) and all(a[1] <= b[1] + 0.02 for a, b in zip(words, words[1:]))
    assert words[-1][2] <= sample["duration"]


def test_action_items_found(sample):
    assert {"by Thursday", "tomorrow"} <= {a["due"] for a in sample["insights"]["actions"]}


def test_audio_is_encrypted_on_disk_and_streams_in_ranges(client, sample):
    from worker import folder
    files = sorted(f.name for f in folder(sample["id"]).iterdir())
    assert files == ["audio.flac.sf", "clean.m4a.sf", "play.m4a.sf"]
    assert all(f.read_bytes()[:4] == b"SFA1" for f in folder(sample["id"]).iterdir())
    url = f"/api/recordings/{sample['id']}/audio"
    whole = client.get(url)
    assert whole.status_code == 200 and whole.content[4:8] == b"ftyp"
    part = client.get(url, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == whole.content[100:200]
    assert client.get(url, headers={"Range": "bytes=999999999-"}).status_code == 416
    assert client.get(url, headers={"Range": "bytes=-50"}).content == whole.content[-50:]


def test_register_from_recording_then_recognise(client, sample):
    guest = sample["speakers"][2]
    base = f"/api/recordings/{sample['id']}"
    assert client.post(f"{base}/speakers/{guest['id']}/enroll", json={"name": "Dr. Sen", "consent": False}).status_code == 422
    r = client.post(f"{base}/speakers/{guest['id']}/enroll", json={"name": "Dr. Sen", "consent": True}).json()
    assert r["speakers"][2]["name"] == "Dr. Sen"
    assert {v["name"] for v in client.get("/api/voices").json()} == {"Ananya", "Rohan", "Dr. Sen"}


def test_identify_a_clip(client, sample):
    clip = (config.DEMO_DIR / "voice-rohan.mp3").read_bytes()
    r = client.post("/api/voices/identify", files={"file": ("clip.mp3", clip)}).json()
    assert r["results"][0]["name"] == "Rohan" and r["results"][0]["state"] == "matched"
    assert r["results"][1]["state"] == "unknown"


def test_sample_with_two_people_or_wrong_person_is_refused(client, sample):
    meeting = (config.DEMO_DIR / "project-review.mp3").read_bytes()
    r = client.post("/api/voices", data={"name": "Mix", "consent": "true"}, files={"file": ("m.mp3", meeting)})
    assert r.status_code == 422 and "More than one voice" in r.json()["detail"]
    rohan = next(v for v in client.get("/api/voices").json() if v["name"] == "Rohan")
    other = (config.DEMO_DIR / "voice-ananya.mp3").read_bytes()
    r = client.post(f"/api/voices/{rohan['id']}/samples", files={"file": ("a.mp3", other)})
    assert r.status_code == 422 and "does not sound like" in r.json()["detail"]


def test_interrupted_job_resumes_from_its_checkpoint(client, sample):
    """Stop during transcription, then continue: speaker separation must not run twice."""
    from worker import folder, worker
    rid = client.post("/api/recordings/demo", json={"voices": False}).json()["id"]
    for _ in range(600):
        if client.get(f"/api/recordings/{rid}/status").json()["stage"] == "words":
            break
        time.sleep(0.2)
    worker.stop()
    assert (folder(rid) / "speakers.ckpt").exists() and not list(folder(rid).glob("upload.*"))
    before = next(s for s in client.get(f"/api/recordings/{rid}/status").json()["stages"] if s["key"] == "speakers")
    worker._stop.clear()
    worker.start()
    r = wait(client, rid)
    assert next(s for s in r["stages"] if s["key"] == "speakers") == before
    assert not list(folder(rid).glob("*.ckpt"))
    assert [s["name"] for s in r["speakers"]] == ["Ananya", "Rohan", "Dr. Sen"]


def test_delete_leaves_nothing_behind(client, sample):
    from worker import folder
    assert client.delete(f"/api/recordings/{sample['id']}").status_code == 204
    assert not folder(sample["id"]).exists()
