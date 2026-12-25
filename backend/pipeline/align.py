"""
Stage 5 — Put a speaker on every word, then build readable sentences.

Each word goes to the speaker whose turn it overlaps most. Turn boundaries and word times are both
only accurate to about a tenth of a second, so the last word of a sentence often falls just across
the line. People rarely swap mid-sentence, so such strays are pulled back to their sentence.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from engine.speakers import Turn
from engine.whisper_onnx import NO_SPACE_LANGS, Word

SENTENCE_END = (".", "?", "!", "।", "。", "？", "！", "…")
ABBREVIATIONS = {"mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "no.", "sr.", "jr."}


@dataclass
class Segment:
    speaker: int
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    overlap: bool = False

    @property
    def confidence(self) -> float:
        return sum(w.prob for w in self.words) / len(self.words) if self.words else 0.0


def ends_sentence(text: str) -> bool:
    t = text.rstrip("\"'”’)")
    return t.endswith(SENTENCE_END) and t.lower() not in ABBREVIATIONS


def assign_speakers(words: list[Word], turns: list[Turn]) -> list[int]:
    if not turns:
        return [0] * len(words)
    labels: list[int] = []
    prev = turns[0].speaker
    lo = 0
    for w in words:
        while lo < len(turns) - 1 and turns[lo].end < w.start - 30:
            lo += 1
        best, best_score = None, 0.0
        for t in turns[lo:]:
            if t.start > w.end:
                break
            ov = min(w.end, t.end) - max(w.start, t.start)
            if ov > 0 and (ov > best_score + 0.02 or (abs(ov - best_score) <= 0.02 and t.speaker == prev)):
                best, best_score = t.speaker, ov
        if best is None:
            mid = (w.start + w.end) / 2
            best = min(turns, key=lambda t: max(t.start - mid, mid - t.end, 0)).speaker
        labels.append(best)
        prev = best
    return _smooth(words, labels)


def _smooth(words: list[Word], labels: list[int]) -> list[int]:
    labels = labels[:]
    start = 0
    for i, w in enumerate(words):
        if not ends_sentence(w.text) and i != len(words) - 1:
            continue
        span = labels[start: i + 1]
        if len(span) >= 3 and len(set(span)) > 1:
            main = max(set(span), key=span.count)
            strays = len(span) - span.count(main)
            if strays <= 2 and span.count(main) >= 2 * strays:
                for j in range(start, i + 1):
                    # At the start ("Excellent, | that will help") a stray is a late speaker change.
                    # Later on, a word set apart by pauses is somebody really cutting in.
                    if labels[j] != main:
                        if all(k != main for k in labels[start: j + 1]):
                            labels[j] = main
                            continue
                        before = words[j].start - words[j - 1].end if j > start else 9
                        after = words[j + 1].start - words[j].end if j < i else 9
                        if min(before, after) < 0.35:
                            labels[j] = main
        start = i + 1
    return labels


def build_segments(words: list[Word], labels: list[int], turns: list[Turn], language: str) -> list[Segment]:
    """One segment per sentence: long enough to read, short enough to subtitle and to jump to."""
    joiner = "" if language in NO_SPACE_LANGS else " "
    segments: list[Segment] = []
    cur: list[Word] = []

    def flush(spk: int):
        if cur:
            text = joiner.join(w.text for w in cur).strip()
            segments.append(Segment(spk, cur[0].start, max(cur[-1].end, cur[0].start + 0.05), text, cur[:]))
            cur.clear()

    for i, (w, spk) in enumerate(zip(words, labels)):
        if cur:
            gap = w.start - cur[-1].end
            length = cur[-1].end - cur[0].start
            stop = ends_sentence(cur[-1].text) and (length >= 1.2 or gap > 0.6)
            comma = cur[-1].text.endswith((",", ";", ":")) and length > 11
            if labels[i - 1] != spk or stop or gap > 1.5 or comma or length > 20:
                flush(labels[i - 1])
        cur.append(w)
    if cur:
        flush(labels[-1])

    for seg in segments:
        shared = sum(max(0.0, min(seg.end, t.end) - max(seg.start, t.start)) for t in turns if t.speaker != seg.speaker)
        seg.overlap = shared > 0.4 * (seg.end - seg.start) or shared > 1.0
    return segments


def move_turns(turns: list, start: float, end: float, old: int, new: int) -> list:
    """After a correction, hand the matching part of the speaker timeline to the right person."""
    out = []
    for a, b, k in turns:
        lo, hi = max(a, start - 0.15), min(b, end + 0.15)
        if k != old or hi - lo <= 0.05:
            out.append([a, b, k])
            continue
        lo = a if lo - a < 0.2 else lo
        hi = b if b - hi < 0.2 else hi
        if lo > a:
            out.append([a, round(lo, 3), old])
        out.append([round(lo, 3), round(hi, 3), new])
        if hi < b:
            out.append([round(hi, 3), b, old])
    return sorted(out)


def refine_turns(words: list[Word], labels: list[int], turns: list) -> list:
    """Carry the word-level corrections back to the timeline, then close the seams they leave."""
    for w, new in zip(words, labels):
        here = [t for t in turns if min(t[1], w.end) - max(t[0], w.start) > 0]
        if here and all(t[2] != new for t in here):
            turns = move_turns(turns, w.start, w.end, here[0][2], new)
    merged: list = []
    for t in sorted(turns):
        same = next((m for m in reversed(merged) if m[2] == t[2]), None)
        if same and t[0] - same[1] < 0.25:
            same[1] = max(same[1], t[1])
        else:
            merged.append(list(t))
    return merged
