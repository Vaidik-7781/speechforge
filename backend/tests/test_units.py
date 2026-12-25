import io
import json
import re

import numpy as np
import pytest

from engine.enhance import estimate_snr
from engine.registry import SPECS
from engine.speakers import Turn, cluster
from engine.whisper_onnx import Word, _merge_punctuation, _repeats
from pipeline import export as ex
from pipeline.align import assign_speakers, build_segments, move_turns, refine_turns
from pipeline.identify import identify
from pipeline.insights import build, chapters, keywords, moments
from pipeline.metrics import diarization_error_rate, normalize, parse_rttm, word_error_rate
from pipeline.preprocess import level, waveform
from pipeline.transcribe import _tidy, _uncovered, plan_windows


def W(text, start, end, p=0.9):
    return Word(text, start, end, p)


# ── metrics ──

def test_wer_counts_each_kind_of_error():
    r = word_error_rate("the quick brown fox jumps", "the quick red fox jumps high")
    assert (r["substitutions"], r["deletions"], r["insertions"]) == (1, 0, 1)
    assert r["wer"] == pytest.approx(0.4)


def test_normalize_ignores_case_punctuation_and_number_style():
    assert normalize("It's nine percent, OK?") == normalize("it is 9% ok")
    assert normalize("नमस्ते, दुनिया।") == ["नमस्ते", "दुनिया"]


def test_wer_needs_a_reference():
    with pytest.raises(ValueError):
        word_error_rate("...", "hello")


def test_der_perfect_with_renamed_speakers_and_swapped():
    ref = [{"start": 0, "end": 5, "speaker": "A"}, {"start": 5, "end": 10, "speaker": "B"}]
    hyp = [{"start": 0, "end": 5, "speaker": "x"}, {"start": 5, "end": 10, "speaker": "y"}]
    assert diarization_error_rate(ref, hyp)["der"] == 0
    one = [{"start": 0, "end": 10, "speaker": "x"}]
    assert diarization_error_rate(ref, one, collar=0)["confusion"] == pytest.approx(0.5, abs=0.01)
    assert diarization_error_rate(ref, [], collar=0)["missed"] == 1.0


def test_rttm_errors_are_explained():
    with pytest.raises(ValueError, match="SPEAKER"):
        parse_rttm("hello")


# ── windows and words ──

def test_windows_respect_limit_and_cover_all_speech():
    rng = np.random.default_rng(3)
    t, speech = 0.0, []
    for _ in range(200):
        t += float(rng.uniform(0.2, 4))
        e = t + float(rng.uniform(0.3, 40))
        speech.append((t, e))
        t = e
    audio = rng.normal(size=int((t + 1) * 16000)).astype(np.float32)
    for limit in (28.0, 14.0):
        win = plan_windows(speech, t + 1, audio, limit)
        assert all(e - s <= limit + 0.41 for s, e in win)
        for s, e in speech:
            covered = sum(max(0, min(e, b) - max(s, a)) for a, b in win)
            assert covered >= e - s - 0.01
        assert all(b[0] >= a[0] for a, b in zip(win, win[1:]))


def test_long_silence_splits_windows():
    assert len(plan_windows([(0, 3), (60, 63)], 70)) == 2


def test_uncovered_speech_is_found():
    gaps = _uncovered([W("hi", 0, 0.5)], [(0, 6)], 0, 6)
    assert gaps == [(0.5, 6)]
    assert _uncovered([W("hi", 0, 2.9), W("you", 3, 6)], [(0, 6)], 0, 6) == []


def test_word_does_not_swallow_a_pause():
    w = _tidy([W("Hello.", 0.0, 6.9)], 0, 7)[0]
    assert w.end == 6.9 and w.end - w.start < 1.0


def test_hindi_is_not_mistaken_for_a_loop():
    from engine.whisper_onnx import _compression
    assert _compression("बहुत अच्छा, हमें शुक्रवार तक रिपोर्ट तैयार करनी है, क्या तुम मेरी मदद करोगे?") < 1.8
    assert _compression("thank you " * 30) > 2.4


def test_repetition_loop_is_cut():
    assert _repeats([5, 6, 7] + [1, 2, 3] * 5) > 0
    assert _repeats(list(range(60))) == 0


def test_punctuation_never_stands_alone():
    out = _merge_punctuation([W(" Hello", 0, 1), W(",", 1, 1), W(" world", 1, 2), W("!", 2, 2)])
    assert [w.text for w in out] == ["Hello,", "world!"]


# ── speakers ──

def test_late_boundary_is_pulled_to_its_sentence():
    words = [W("Done.", 0, 1), W("Excellent,", 1.4, 1.8), W("that", 2.3, 2.5), W("will", 2.5, 2.7), W("help", 2.7, 3.0), W("us.", 3.0, 3.3)]
    turns = [Turn(0, 2.0, 0), Turn(2.0, 3.4, 1)]
    labels = assign_speakers(words, turns)
    assert labels == [0, 1, 1, 1, 1, 1]
    fixed = refine_turns(words, labels, [[0, 2.0, 0], [2.0, 3.4, 1]])
    assert fixed[1][0] < 1.4 and fixed[1][2] == 1 and fixed[0][1] <= fixed[1][0] + 1e-6


def test_real_interjection_survives():
    words = [W("So", 0, .2), W("we", .2, .4), W("should", .4, .8), W("Yes.", 1.5, 1.8), W("go", 2.4, 2.6), W("now.", 2.6, 3)]
    assert assign_speakers(words, [Turn(0, 0.9, 0), Turn(1.4, 1.9, 1), Turn(2.3, 3, 0)])[3] == 1


def test_segments_break_on_speaker_and_sentence():
    words = [W("One", 0, 1), W("sentence.", 1, 2), W("Two.", 2.1, 4), W("Other", 4.2, 5)]
    segs = build_segments(words, [0, 0, 0, 1], [Turn(0, 4, 0), Turn(4, 5, 1)], "en")
    assert [(s.speaker, s.text) for s in segs] == [(0, "One sentence."), (0, "Two."), (1, "Other")]


def test_move_turns_keeps_total_time():
    out = move_turns([[0, 10, 0], [10, 20, 1]], 4, 6, 0, 1)
    assert sum(b - a for a, b, _ in out) == pytest.approx(20)
    assert any(k == 1 and a < 5 < b for a, b, k in out)


def _voices(k, n, noise=0.35, seed=0):
    rng = np.random.default_rng(seed)
    c = rng.normal(size=(k, 256))
    c /= np.linalg.norm(c, axis=1, keepdims=True)
    x = np.repeat(c, n, 0) + noise * rng.normal(size=(k * n, 256)) / 16
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


@pytest.mark.parametrize("k", [1, 2, 4, 7])
def test_clustering_counts_speakers(k):
    x = _voices(k, 12)
    keys = [(i, 0) for i in range(len(x))]
    labels, centroids = cluster(x, np.full(len(x), 5.0), keys, None, 0.7)
    assert len(centroids) == k
    assert all(len(set(labels[i * 12: (i + 1) * 12])) == 1 for i in range(k))


def test_known_speaker_count_is_honoured():
    x = _voices(4, 10)
    keys = [(i, 0) for i in range(len(x))]
    for n in (2, 4, 6):
        assert len(cluster(x, np.full(len(x), 5.0), keys, n, 0.7)[1]) == n


def test_identify_is_one_to_one_and_knows_strangers():
    v = _voices(3, 1, 0)
    out = identify(v, [("a", "Asha", [v[1]]), ("b", "Bela", [v[0]])])
    assert [m.name for m in out] == ["Bela", "Asha", None]
    assert out[2].state == "unknown"
    assert identify(v, [])[0].state == "unknown"


# ── audio ──

def test_level_and_waveform():
    t = np.arange(32000) / 16000
    quiet = (0.001 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    loud = level(quiet)
    assert 0.05 < np.sqrt((loud ** 2).mean()) < 0.2 and np.abs(loud).max() <= 1
    p = waveform(loud)
    assert len(p) <= 1600 and max(p) == 100


def test_snr_orders_clean_above_noisy():
    rng = np.random.default_rng(0)
    speech = np.concatenate([rng.normal(0, 0.1, 8000) if i % 2 else rng.normal(0, 0.0005, 8000) for i in range(20)])
    assert estimate_snr(speech.astype(np.float32)) > 30 > estimate_snr((speech + rng.normal(0, 0.05, len(speech))).astype(np.float32))


# ── insights ──

def seg(i, who, text, start=None):
    start = i * 5.0 if start is None else start
    return {"id": str(i), "speaker_id": who, "start": start, "end": start + 4, "text": text, "words": [], "confidence": 0.95, "tone": None}


def test_action_items_carry_a_due_date():
    m = moments([seg(0, "a", "I will send the report by Friday."), seg(1, "b", "Can you review the slides tomorrow?"),
                 seg(2, "a", "The weather is nice."), seg(3, "a", "We have decided to use Whisper.")])
    assert [(a["kind"], a["due"]) for a in m["actions"]] == [("promise", "by Friday"), ("request", "tomorrow")]
    assert len(m["decisions"]) == 1 and m["questions"][0]["answer"]["segment_id"] == "2"


def test_hindi_insights():
    m = moments([seg(0, "a", "हमें शुक्रवार तक रिपोर्ट तैयार करनी है।")])
    assert m["actions"][0]["due"] == "शुक्रवार तक"
    assert any("रिपोर्ट" in k["term"] for k in keywords([seg(0, "a", "रिपोर्ट तैयार है"), seg(1, "a", "रिपोर्ट भेज दो")]))


def test_insights_on_almost_nothing():
    out = build([seg(0, "a", "Hi.")], [{"id": "a"}], [[0, 1, 0]], 5)
    assert out["summary"] == [] and out["stats"]["words"] == 1


def test_chapters_find_the_topic_change():
    a = ["the engine needs oil and a new piston ring", "check the engine piston and the oil filter", "the oil pump feeds the engine"]
    b = ["bake the bread dough with flour and yeast", "knead the dough then let the yeast rise", "flour and butter make the bread soft"]
    segs = [seg(i, "a", (a if i < 40 else b)[i % 3]) for i in range(80)]
    ch = chapters(segs, 400)
    assert len(ch) == 2 and abs(ch[1]["start"] - 200) < 40


# ── exports ──

REC = {"id": "x", "title": "Team: review/1", "language": "en", "language_name": "English", "duration": 12.0, "created_at": "2026-01-01T00:00:00Z",
       "speakers": [{"id": "a", "idx": 0, "name": "Asha K"}], "turns": [[0.5, 3.0, 0]],
       "segments": [{**seg(0, "a", "=SUM(A1) & <b>", 0.5), "speaker": "Asha K", "words": [["=SUM(A1)", 0.5, 1.0, 0.9], ["&", 1, 1.2, 0.9], ["<b>", 1.2, 2, 0.9]],
                     "translation": None, "overlap": False, "edited": False, "starred": True, "note": None}]}
REC["insights"] = build(REC["segments"], REC["speakers"], REC["turns"], 12)


def test_every_export_format():
    out = {f: ex.export(REC, f) for f in ex.FORMATS}
    assert re.search(r"1\n00:00:00,500 --> 00:00:04,500\nAsha K: =SUM", out["srt"].decode())
    assert out["vtt"].decode().startswith("WEBVTT\n\n00:00:00.500 -->") and "&lt;b&gt;" in out["vtt"].decode()
    assert "'=SUM(A1)" in out["csv"].decode("utf-8-sig")
    assert out["rttm"].decode() == "SPEAKER Team_review_1 1 0.500 2.500 <NA> <NA> Asha_K <NA> <NA>\n"
    assert parse_rttm(out["rttm"].decode())[0]["speaker"] == "Asha_K"
    assert json.loads(out["json"])["segments"][0]["words"][0]["word"] == "=SUM(A1)"
    from docx import Document
    assert "Transcript" in [p.text for p in Document(io.BytesIO(out["docx"])).paragraphs]
    assert ex.filename("Team: review/1", "txt") == "Team review1.txt"


def test_clock():
    assert ex.clock(3661.5) == "1:01:01" and ex.clock(3661.5, ",") == "01:01:01,500" and ex.clock(59.9996, ",") == "00:01:00,000"


# ── encryption and models ──

def test_encrypted_file_ranges_and_tampering(tmp_path):
    from cryptography.exceptions import InvalidTag
    from security import BLOCK, SealedFile, encrypt_file
    data = np.random.default_rng(0).integers(0, 256, BLOCK * 2 + 777, np.uint8).tobytes()
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(data)
    encrypt_file(src, dst)
    f = SealedFile(dst)
    assert f.size == len(data) and data[1000:1100] not in dst.read_bytes()
    for a, b in [(0, len(data) - 1), (0, 0), (BLOCK - 5, BLOCK + 5), (BLOCK * 2 + 700, len(data) - 1)]:
        assert b"".join(f.stream(a, b)) == data[a: b + 1]
    raw = bytearray(dst.read_bytes())
    raw[200] ^= 1
    dst.write_bytes(raw)
    with pytest.raises(InvalidTag):
        list(SealedFile(dst).stream())


def test_registry_is_complete():
    assert all(re.fullmatch(r"[0-9a-f]{64}", s.sha256) and s.url.startswith("https://") for s in SPECS.values())
