"""
What was said, in short. Everything here is computed from the transcript on this machine, on demand,
so corrections to text or speakers show up at once. The summary is extractive: it only ever quotes
sentences that were really spoken, each with its speaker and time.
"""

from __future__ import annotations

import re
from collections import Counter

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

HINDI_STOP = set("है हैं था थी थे हो हूँ हूं का की के को में से पर और या कि यह ये वह वे जो तो ही भी नहीं न ने एक इस उस अब हम "
                 "आप मैं मैंने मेरी मेरे मेरा तुम हमें अपने अपनी अपना क्या कर रहा रही रहे गया गई लिया दिया करना करनी करने लिए बहुत "
                 "कुछ सारा तक बारे जी हाँ हां बात आज कल साथ वाला वाली वाले होगा होगी करेंगे चाहिए".split())
SPEECH_STOP = set("yeah yes no okay ok right well like just really know think going gonna want said say says thing things "
                  "actually maybe lot got get good great let us sure mean kind sort bit way come make take look oh uh um hmm "
                  "hello hi thanks thank morning everyone don didn doesn isn ve ll re did does doing done way much many one two "
                  "three need needs time people today tomorrow yesterday person perfect excellent agreed question ask asked send sent start started show yet names name concern hears stuff".split())
STOP = set(ENGLISH_STOP_WORDS) | SPEECH_STOP | HINDI_STOP
FILLERS = re.compile(r"\b(um+|uh+|erm|hmm+|you know|i mean|sort of|kind of|basically|actually|literally)\b", re.I)
TOKEN = r"(?u)[^\W\d_][\w\u0900-\u0D7F'’-]+"

_DAY = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_WHEN = re.compile(
    rf"\b((?:by|on|before|until|next|this)\s+(?:next\s+|this\s+)?(?:{_DAY}|week|month|january|february|march|april|may|june|july|"
    rf"august|september|october|november|december)(?:\s+(?:morning|afternoon|evening|night))?(?:\s+\d{{1,2}})?|"
    rf"(?:by\s+)?(?:tomorrow|tonight|end of (?:the )?(?:day|week|month))(?:\s+(?:morning|afternoon|evening))?|in \w+ (?:days?|weeks?|months?))\b"
    r"|(?:सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)(?: तक| को)?|आज शाम|कल(?= तक)", re.I)
_PROMISE = re.compile(r"\b(i(?:'ll| will| am going to|'m going to| can take| should)|we(?:'ll| will| are going to|'re going to))\s+"
                      r"(?!be able|see\b|have decided)\w+", re.I)
_REQUEST = re.compile(r"\b(can|could|would|will) you (please )?(send|share|check|write|finish|prepare|update|add|fix|review|call|email|make|"
                      r"look into|take|create|test|schedule|confirm|follow up|help|bring|get)\b|^please\b|\bplease (send|share|check|write|"
                      r"finish|prepare|update|add|fix|review|call|email|make|show|create|test|schedule|confirm|remember|bring|keep)\b", re.I)
_DUTY = re.compile(r"\b(we|you|i|they|\w+)( also| still)? (need|needs|have|has) to (?!be\b|know\b|decide\b)\w+|\baction item\b|\bto-?do\b|\bdeadline\b", re.I)
_HINDI_DUTY = re.compile(r"(करनी है|करना है|करने हैं|करना होगा|करनी होगी|भेज दूँगा|भेज दूंगा|भेज दूँगी|भेज दूंगी|कर दूँगा|कर दूंगा|कर दूँगी|कर दूंगी|कर लूँगा|कर लूंगा)")
_DECISION = re.compile(r"\b(we(?:'ve| have)? (?:decided|agreed)|(?:let's|let us|we(?:'ll| will)) go with|it(?:'s| is) decided|decision is|"
                       r"we(?:'re| are) going with|final decision|settled on|approved)\b|तय (किया|हुआ|कर लिया)", re.I)


def _vectors(texts: list[str]):
    """TF-IDF rows, or None when there is not enough vocabulary to compare anything."""
    try:
        return TfidfVectorizer(token_pattern=TOKEN, stop_words=list(STOP), sublinear_tf=True).fit_transform(texts)
    except ValueError:
        return None


def summarize(segs: list[dict], limit: int | None = None) -> list[dict]:
    """TextRank over sentence similarity, then maximal marginal relevance so the picks do not repeat each other."""
    pool = [s for s in segs if len(s["text"].split()) >= 6]
    if len(pool) < 4:
        return []
    k = limit or int(np.clip(round(len(pool) ** 0.6), 3, 8))
    X = _vectors([s["text"] for s in pool[:1500]])
    if X is None:
        return []
    pool = pool[: X.shape[0]]
    S = (X @ X.T).toarray()
    np.fill_diagonal(S, 0)
    P = S / np.maximum(S.sum(1, keepdims=True), 1e-9)
    # Start from how much a sentence says, not from a flat guess, so short transcripts still rank sensibly.
    prior = np.asarray(X.sum(1)).ravel()
    for i, s in enumerate(pool):
        words = len(s["text"].split())
        prior[i] *= (1.25 if _DECISION.search(s["text"]) or _DUTY.search(s["text"]) else 1.0) * (0.5 if s["text"].strip().endswith("?") else 1.0) \
            * (0.75 if words > 45 else 1.0) * (0.4 + 0.6 * s.get("confidence", 1.0))
    prior /= prior.sum() or 1
    r = prior.copy()
    for _ in range(40):
        r = 0.4 * prior + 0.6 * (P.T @ r)
    chosen: list[int] = []
    while len(chosen) < min(k, len(pool)):
        gain = r / r.max() - (0.7 * S[:, chosen].max(1) if chosen else 0)
        gain[chosen] = -9
        chosen.append(int(gain.argmax()))
    return [_quote(pool[i]) for i in sorted(chosen)]


def keywords(segs: list[dict], limit: int = 12, people: frozenset = frozenset()) -> list[dict]:
    texts = [s["text"] for s in segs]
    try:
        vec = TfidfVectorizer(token_pattern=TOKEN, stop_words=list(STOP), ngram_range=(1, 2), sublinear_tf=True)
        X = vec.fit_transform(texts)
    except ValueError:
        return []
    names = vec.get_feature_names_out()
    score = np.asarray(X.sum(0)).ravel()
    count = np.asarray((X > 0).sum(0)).ravel()
    joined = " \n ".join(texts).lower()
    out: list[dict] = []
    for i in np.argsort(-score * np.array([1.35 if " " in n else 1.0 for n in names]) * (1 + 0.35 * (count > 1))):
        term = names[i]
        if " " in term and term not in joined:       # the words were only neighbours after stop words were removed
            continue
        parts = set(term.split())
        if "'" in term or "’" in term:               # contractions: didn't, I'm, let's
            continue
        if parts & people or any(parts & set(o["term"].split()) for o in out) or len(term) < 3:
            continue
        if count[i] < 2 and len(segs) > 12 and " " not in term:      # one stray mention is not a topic
            continue
        out.append({"term": term, "count": int(count[i])})
        if len(out) == limit:
            break
    return out


def moments(segs: list[dict]) -> dict:
    actions, decisions, questions = [], [], []
    for i, s in enumerate(segs):
        t = s["text"]
        if t.rstrip().endswith(("?", "？")):
            nxt = next((n for n in segs[i + 1: i + 4] if n["speaker_id"] != s["speaker_id"]), None)
            questions.append({**_quote(s), "answer": _quote(nxt) if nxt and nxt["start"] - s["end"] < 8 else None})
        if _DECISION.search(t):
            decisions.append(_quote(s))
        elif _PROMISE.search(t) or _REQUEST.search(t) or _DUTY.search(t) or _HINDI_DUTY.search(t):
            when = _WHEN.search(t)
            kind = "promise" if _PROMISE.search(t) else "request" if _REQUEST.search(t) else "task"
            actions.append({**_quote(s), "due": when.group(0).strip() if when else None, "kind": kind})
    return {"actions": actions, "decisions": decisions, "questions": questions}


def chapters(segs: list[dict], duration: float) -> list[dict]:
    """TextTiling: a chapter starts where the vocabulary before and after a point has the least in common."""
    if duration < 240 or len(segs) < 24:
        return []
    X = _vectors([s["text"] for s in segs])
    if X is None:
        return []
    X = X.toarray()
    span = max(6, min(20, len(segs) // 10))
    depth = np.zeros(len(segs))
    sim = np.ones(len(segs))
    for i in range(span // 2, len(segs) - span // 2):
        a, b = X[max(0, i - span): i].sum(0), X[i: i + span].sum(0)
        sim[i] = a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1)
    for i in range(len(segs)):
        depth[i] = sim[max(0, i - span): i + 1].max() + sim[i: i + span + 1].max() - 2 * sim[i]
    want = int(np.clip(duration / 300, 2, 12))
    min_gap = max(60.0, duration / (want * 2.5))
    cuts = [0]
    for i in np.argsort(-depth):
        i = int(i)
        if len(cuts) >= want or depth[i] <= depth.mean():
            break
        if all(abs(segs[i]["start"] - segs[c]["start"]) >= min_gap for c in cuts) and duration - segs[i]["start"] >= min_gap / 2:
            cuts.append(i)
    cuts.sort()
    out = []
    for n, c in enumerate(cuts):
        end = cuts[n + 1] if n + 1 < len(cuts) else len(segs)
        terms = [k["term"] for k in keywords(segs[c:end], 3)]
        title = ", ".join(terms).capitalize() or f"Part {n + 1}"
        out.append({"title": title, "start": segs[c]["start"] if c else 0.0,
                    "end": segs[end]["start"] if end < len(segs) else duration})
    return out if len(out) > 1 else []


def talk_stats(segs: list[dict], speakers: list[dict], turns: list, duration: float) -> dict:
    per = {s["id"]: {"speaker_id": s["id"], "seconds": 0.0, "words": 0, "turns": 0, "longest": 0.0, "questions": 0,
                     "fillers": 0, "interruptions": 0, "tones": Counter()} for s in speakers}
    prev = None
    run_start = 0.0
    for s in segs:
        p = per.get(s["speaker_id"])
        if not p:
            continue
        p["seconds"] += s["end"] - s["start"]
        p["words"] += len(s["words"]) if s.get("words") else len(s["text"].split())
        p["questions"] += s["text"].rstrip().endswith(("?", "？"))
        p["fillers"] += len(FILLERS.findall(s["text"]))
        if s.get("tone"):
            p["tones"][s["tone"]] += 1
        if not prev or prev["speaker_id"] != s["speaker_id"]:
            p["turns"] += 1
            run_start = s["start"]
            # started talking clearly before the other person finished
            if prev and prev["end"] - s["start"] > 0.3:
                p["interruptions"] += 1
        p["longest"] = max(p["longest"], s["end"] - run_start)
        prev = s
    talk = sum(p["seconds"] for p in per.values()) or 1.0
    rows = []
    for p in per.values():
        rows.append({**p, "tones": dict(p["tones"]), "seconds": round(p["seconds"], 1), "longest": round(p["longest"], 1),
                     "share": round(p["seconds"] / talk, 4), "wpm": round(p["words"] / p["seconds"] * 60) if p["seconds"] > 2 else None})
    speech = _union([(t[0], t[1]) for t in turns]) if turns else talk
    shares = np.array([r["share"] for r in rows if r["share"] > 0])
    balance = float(-(shares * np.log(shares)).sum() / np.log(len(shares))) if len(shares) > 1 else None
    total = sum(t[1] - t[0] for t in turns)
    return {
        "speakers": sorted(rows, key=lambda r: -r["seconds"]), "words": sum(r["words"] for r in rows),
        "speech_seconds": round(speech, 1), "silence_seconds": round(max(0.0, duration - speech), 1),
        "overlap_seconds": round(max(0.0, total - speech), 1), "balance": round(balance, 3) if balance is not None else None,
        "confidence": round(float(np.average([s["confidence"] for s in segs], weights=[max(0.1, s["end"] - s["start"]) for s in segs])), 4) if segs else None,
    }


def build(segs: list[dict], speakers: list[dict], turns: list, duration: float) -> dict:
    people = frozenset(w for s in speakers for w in s.get("name", "").lower().split())      # people are not topics
    return {"summary": summarize(segs), "keywords": keywords(segs, people=people), **moments(segs),
            "chapters": chapters(segs, duration), "stats": talk_stats(segs, speakers, turns, duration)}


def _quote(s: dict) -> dict:
    return {"segment_id": s["id"], "speaker_id": s["speaker_id"], "start": s["start"], "end": s["end"], "text": s["text"]}


def _union(spans: list[tuple[float, float]]) -> float:
    total, end = 0.0, 0.0
    for a, b in sorted(spans):
        total += max(0.0, b - max(a, end))
        end = max(end, b)
    return total
