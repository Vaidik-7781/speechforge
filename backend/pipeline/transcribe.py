"""
Stage 4 — Transcription with word timestamps.

Whisper works on windows of up to 30 s. Cutting a recording blindly every 30 s splits words
and feeds it silence, which is when Whisper invents text. So windows are built from the speech
regions the diarizer found, always cut in a pause, and long silences are never sent at all.

Whisper can also stop early after a pause inside a window. Any stretch of speech that came back
without words is transcribed again on its own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import numpy as np

from engine.whisper_onnx import SR, WhisperONNX, Word
from utils.errors import TranscriptionError
from utils.logger import get_logger

logger = get_logger(__name__)

MAX_WINDOW = 28.0
# Whisper spells these scripts with several tokens per letter, so a full window would run out of tokens.
DENSE_SCRIPTS = {"hi", "mr", "ne", "sa", "bn", "as", "ta", "te", "kn", "ml", "gu", "pa", "si", "my", "km", "lo", "ka", "hy", "am"}
DENSE_WINDOW = 14.0
BREAK_ON_SILENCE = 2.5
PAD = 0.2
RECOVER_MIN_S = 1.4

LANGUAGES = {
    "en": "English", "hi": "Hindi", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "mr": "Marathi",
    "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu", "as": "Assamese",
    "ne": "Nepali", "sa": "Sanskrit", "sd": "Sindhi", "si": "Sinhala", "es": "Spanish", "fr": "French",
    "de": "German", "pt": "Portuguese", "it": "Italian", "nl": "Dutch", "ru": "Russian", "ar": "Arabic",
    "tr": "Turkish", "id": "Indonesian", "vi": "Vietnamese", "th": "Thai", "ja": "Japanese", "ko": "Korean",
    "zh": "Chinese",
}

# What Whisper tends to write over music, applause or noise. Only dropped when it stands alone and is unsure.
_STOCK = re.compile(
    r"^(thanks?( you)?( so much| very much)?( for watching)?|please subscribe|subscribe|you|bye|okay|so|the end|"
    r"subtitles by .*|transcribed by .*|www\..*)[.! ]*$", re.I)


@dataclass
class Transcript:
    language: str
    language_prob: float
    words: list[Word]
    dropped: int = 0
    recovered: int = 0


def plan_windows(speech: list[tuple[float, float]], total: float, audio: np.ndarray | None = None,
                 limit: float = MAX_WINDOW) -> list[tuple[float, float]]:
    """Pack speech regions into windows of at most `limit` seconds, cutting at pauses."""
    pieces: list[tuple[float, float]] = []
    for s, e in speech:
        while e - s > limit:
            cut = s + limit - 2
            if audio is not None:        # one unbroken stretch of speech: cut at its quietest moment
                a, b = int((s + limit * 0.7) * SR), int((s + limit) * SR)
                frame = SR // 20
                energy = (audio[a:b][: (b - a) // frame * frame].reshape(-1, frame) ** 2).mean(1)
                cut = (a + (int(energy.argmin()) + 0.5) * frame) / SR
            pieces.append((s, cut))
            s = cut
        pieces.append((s, e))

    windows: list[tuple[float, float]] = []
    current: list[tuple[float, float]] = []
    for piece in pieces:
        while current and (piece[1] - current[0][0] > limit or piece[0] - current[-1][1] > BREAK_ON_SILENCE):
            if piece[0] - current[-1][1] > BREAK_ON_SILENCE or len(current) == 1:
                keep = len(current)
            else:                        # full: close the window at the widest pause in its second half
                gaps = [(current[i + 1][0] - current[i][1], i + 1) for i in range(len(current) - 1)
                        if current[i][1] - current[0][0] >= (current[-1][1] - current[0][0]) / 2]
                tail_gap = piece[0] - current[-1][1]
                best = max(gaps, default=(0, len(current)))
                keep = best[1] if best[0] > tail_gap else len(current)
            windows.append((current[0][0], current[keep - 1][1]))
            current = current[keep:]
        current.append(piece)
    if current:
        windows.append((current[0][0], current[-1][1]))
    return [(max(0.0, s - PAD), min(total, e + PAD)) for s, e in windows]


def detect_language(model: WhisperONNX, audio: np.ndarray, windows) -> tuple[str, float]:
    """Vote over up to four of the longest windows, so one odd passage cannot decide for the file."""
    picks = sorted(sorted(windows, key=lambda w: w[0] - w[1])[:4])
    total: dict[str, float] = {}
    for s, e in picks:
        for code, p in model.language_probs(model.encode(audio[int(s * SR): int(e * SR)])).items():
            total[code] = total.get(code, 0.0) + p / len(picks)
    best = max(total, key=total.get)
    return best, total[best]


def transcribe(model: WhisperONNX, audio: np.ndarray, speech: list[tuple[float, float]], language: str = "auto",
               progress: Callable[[float], None] | None = None) -> Transcript:
    total = len(audio) / SR
    windows = plan_windows(speech, total, audio)
    if not windows:
        raise TranscriptionError("No speech was found in this recording.")
    prob = 1.0
    if language == "auto":
        language, prob = detect_language(model, audio, windows)
        logger.info(f"Language: {language} ({prob:.0%})")
    elif language not in model.lang_token:
        raise TranscriptionError(f"Whisper does not support the language '{language}'.")

    if language in DENSE_SCRIPTS:
        windows = plan_windows(speech, total, audio, DENSE_WINDOW)

    out = Transcript(language, prob, [])
    whole = sum(e - s for s, e in windows)
    done = 0.0
    for s, e in windows:
        words, dropped = _window(model, audio, s, e, language)
        out.dropped += dropped
        for a, b in _uncovered(words, speech, s, e):
            extra, _ = _window(model, audio, max(s, a - 0.15), min(e, b + 0.15), language, strict=True)
            extra = [w for w in extra if a - 0.3 <= (w.start + w.end) / 2 <= b + 0.3]
            if extra:
                out.recovered += len(extra)
                words = sorted([*words, *extra], key=lambda w: w.start)
        out.words.extend(words)
        done += e - s
        if progress:
            progress(min(1.0, done / whole))
    if not out.words:
        raise TranscriptionError("Speech was detected, but no words could be recognised. Try a larger Whisper model.")
    return out


def _window(model, audio, s, e, language, strict=False) -> tuple[list[Word], int]:
    clip = audio[int(s * SR): int(e * SR)]
    r = model.transcribe_chunk(clip, language)
    if not r.words:
        return [], int(bool(r.text))
    unsure = r.avg_logprob < -0.6 or r.no_speech_prob > 0.4
    if (_STOCK.match(r.text) and unsure) or (strict and (r.avg_logprob < -0.9 or _STOCK.match(r.text))):
        return [], 1
    words = [Word(w.text, w.start + s, w.end + s, w.prob) for w in r.words]
    return _tidy(words, s, e), 0


def _tidy(words: list[Word], s: float, e: float) -> list[Word]:
    """Cross-attention lets a word next to a pause swallow the pause. Pull such words back to a natural length."""
    for i, w in enumerate(words):
        limit = 0.35 + 0.09 * len(w.text)
        if w.end - w.start > max(1.0, limit):
            opens = i == 0 or words[i - 1].text[-1:] in ".?!।,"
            if opens:
                w.start = w.end - limit
            else:
                w.end = w.start + limit
        if w.end - w.start < 0.04:
            nxt = words[i + 1].start if i + 1 < len(words) else e
            w.end = min(max(w.start + 0.08, w.end), max(nxt, w.start + 0.04))
        w.start, w.end = round(max(s, w.start), 3), round(min(e, max(w.end, w.start + 0.02)), 3)
    return words


def _uncovered(words: list[Word], speech, s: float, e: float) -> list[tuple[float, float]]:
    """Speech regions of this window in which no word was placed."""
    gaps = []
    marks = [(w.start, w.end) for w in words]
    for a, b in speech:
        a, b = max(a, s), min(b, e)
        if b - a < RECOVER_MIN_S:
            continue
        pos = a
        for ws, we in marks:
            if we <= pos or ws >= b:
                continue
            if ws - pos >= RECOVER_MIN_S:
                gaps.append((pos, ws))
            pos = max(pos, we)
        if b - pos >= RECOVER_MIN_S:
            gaps.append((pos, b))
    return gaps
