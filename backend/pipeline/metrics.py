"""Accuracy metrics: word error rate for transcripts, diarization error rate for speakers."""

from __future__ import annotations

import re
import unicodedata

import numpy as np
from scipy.optimize import linear_sum_assignment

_NUM = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_CONTRACTIONS = {"i'm": "i am", "it's": "it is", "that's": "that is", "don't": "do not", "didn't": "did not",
                 "can't": "cannot", "won't": "will not", "i'll": "i will", "we'll": "we will", "you're": "you are",
                 "we're": "we are", "they're": "they are", "i've": "i have", "we've": "we have", "let's": "let us",
                 "isn't": "is not", "doesn't": "does not", "there's": "there is", "what's": "what is"}


def normalize(text: str) -> list[str]:
    """Lower-case, drop punctuation, unify contractions and small numbers. Works for any script."""
    text = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    for a, b in _CONTRACTIONS.items():
        text = re.sub(rf"\b{re.escape(a)}\b", b, text)
    text = text.replace("%", " percent ").replace("'", "")
    text = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    return [_NUM.get(w, w) for w in text.split()]


def word_error_rate(reference: str, hypothesis: str) -> dict:
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        raise ValueError("The reference transcript has no words in it.")
    n, m = len(ref), len(hyp)
    d = np.zeros((n + 1, m + 1), np.int32)
    d[:, 0], d[0, :] = np.arange(n + 1), np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]))
    ops, i, j = [], n, m
    while i or j:
        if i and j and d[i, j] == d[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("equal" if ref[i - 1] == hyp[j - 1] else "replace", ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and d[i, j] == d[i - 1, j] + 1:
            ops.append(("delete", ref[i - 1], ""))
            i -= 1
        else:
            ops.append(("insert", "", hyp[j - 1]))
            j -= 1
    ops.reverse()
    count = lambda k: sum(o[0] == k for o in ops)
    return {
        "wer": round(float(d[n, m]) / n, 4), "accuracy": round(max(0.0, 1 - float(d[n, m]) / n), 4),
        "reference_words": n, "hypothesis_words": m,
        "substitutions": count("replace"), "deletions": count("delete"), "insertions": count("insert"),
        "diff": [{"op": o, "ref": r, "hyp": h} for o, r, h in ops],
    }


def parse_rttm(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        p = line.split()
        if len(p) >= 8 and p[0] == "SPEAKER":
            try:
                start, dur = float(p[3]), float(p[4])
            except ValueError as exc:
                raise ValueError(f"Bad RTTM line: {line[:80]}") from exc
            out.append({"start": start, "end": start + dur, "speaker": p[7]})
    if not out:
        raise ValueError("No SPEAKER lines found. Paste a standard RTTM file.")
    return out


def diarization_error_rate(reference: list[dict], hypothesis: list[dict], collar: float = 0.25) -> dict:
    """NIST-style DER on a 10 ms grid, with a no-score collar around reference boundaries."""
    step = 0.01
    end = max([s["end"] for s in reference] + [s["end"] for s in hypothesis])
    n = int(np.ceil(end / step)) + 1

    def grid(segs):
        names = sorted({s["speaker"] for s in segs})
        g = np.zeros((n, len(names)), bool)
        for s in segs:
            g[int(round(s["start"] / step)): int(round(s["end"] / step)), names.index(s["speaker"])] = True
        return names, g

    rn, R = grid(reference)
    hn, H = grid(hypothesis) if hypothesis else ([], np.zeros((n, 0), bool))
    scored = np.ones(n, bool)
    if collar:
        for s in reference:
            for b in (s["start"], s["end"]):
                scored[max(0, int((b - collar) / step)): int((b + collar) / step)] = False
    R, H = R[scored], H[scored]
    total = R.sum()
    if not total:
        raise ValueError("Nothing left to score after applying the collar.")
    co = R.T.astype(np.float64) @ H.astype(np.float64) if H.shape[1] else np.zeros((len(rn), 0))
    r, c = linear_sum_assignment(-co) if co.size else ([], [])
    nr, nh = R.sum(1), H.sum(1)
    correct = np.zeros(len(R), int)
    for a, b in zip(r, c):
        correct += R[:, a] & H[:, b]
    miss = np.maximum(nr - nh, 0).sum()
    fa = np.maximum(nh - nr, 0).sum()
    conf = (np.minimum(nr, nh) - correct).sum()
    return {
        "der": round(float(miss + fa + conf) / float(total), 4), "missed": round(float(miss / total), 4),
        "false_alarm": round(float(fa / total), 4), "confusion": round(float(conf / total), 4),
        "reference_speakers": len(rn), "found_speakers": len(hn), "collar": collar,
        "scored_seconds": round(float(scored.sum() * step), 1),
        "mapping": {hn[b]: rn[a] for a, b in zip(r, c) if co[a, b] > 0},
    }
