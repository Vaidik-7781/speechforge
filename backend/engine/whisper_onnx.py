"""
Whisper on ONNX Runtime with word-level timestamps.

The encoder and decoder are OpenAI's weights exported to ONNX and quantized to int8.
On top of them this module implements what the reference PyTorch package does:

  - language detection averaged over several windows
  - greedy decoding with temperature fallback and repetition detection
  - per-token confidence and no-speech probability, used to drop hallucinated text
  - word timing by dynamic time warping over the cross-attention of the alignment heads
"""

from __future__ import annotations

import base64
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import librosa
import numpy as np
import onnxruntime as ort
from scipy.ndimage import median_filter

from engine.runtime import session

SR = 16_000
HOP = 160
N_FFT = 400
FRAMES_30S = 3000
SECONDS_PER_AUDIO_TOKEN = 0.02
MAX_NEW_TOKENS = 400

# (layer, head) pairs that track the audio, from OpenAI's whisper package.
ALIGNMENT_HEADS = {
    "tiny": [(2, 2), (3, 0), (3, 2), (3, 3), (3, 4), (3, 5)],
    "base": [(3, 1), (4, 2), (4, 3), (4, 7), (5, 1), (5, 2), (5, 4), (5, 6)],
    "small": [(5, 3), (5, 9), (8, 0), (8, 4), (8, 7), (8, 8), (9, 0), (9, 7), (9, 9), (10, 5)],
    "turbo": [(2, 4), (2, 11), (3, 3), (3, 6), (3, 11), (3, 14)],
}

NO_SPACE_LANGS = {"zh", "ja", "th", "lo", "my", "yue"}
PREPEND_PUNCT = "\"'“¿([{-"
APPEND_PUNCT = "\"'.。,，!！?？:：”)]}、।"


@dataclass
class Word:
    text: str
    start: float
    end: float
    prob: float


@dataclass
class ChunkResult:
    text: str
    words: list[Word] = field(default_factory=list)
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0
    compression: float = 0.0


class WhisperONNX:
    def __init__(self, model_dir: Path, size: str):
        self.size = size
        self.encoder = session(model_dir / "encoder.onnx")
        self.decoder = session(model_dir / "decoder.onnx")
        meta = self.encoder.get_modelmeta().custom_metadata_map
        ints = lambda k: [int(x) for x in meta[k].split(",") if x]
        self.n_mels = int(meta["n_mels"])
        self.n_layer = int(meta["n_text_layer"])
        self.n_state = int(meta["n_text_state"])
        self.n_ctx = int(meta["n_text_ctx"])
        self.eot = int(meta["eot"])
        self.sot = int(meta["sot"])
        self.no_speech = int(meta["no_speech"])
        self.no_timestamps = int(meta["no_timestamps"])
        self.task_token = {"transcribe": int(meta["transcribe"]), "translate": int(meta["translate"])}
        self.lang_token = dict(zip(meta["all_language_codes"].split(","), ints("all_language_tokens")))
        self.suppress = np.array(sorted(set(ints("non_speech_tokens")) | set(range(self.eot + 1, int(meta["n_vocab"])))))
        self.blank = int(meta["blank_id"])
        self.mel_filters = librosa.filters.mel(sr=SR, n_fft=N_FFT, n_mels=self.n_mels).astype(np.float32)

        self.vocab: dict[int, bytes] = {}
        for line in (model_dir / "tokens.txt").read_text(encoding="utf-8").splitlines():
            piece, _, idx = line.rpartition(" ")
            if idx:
                self.vocab[int(idx)] = base64.b64decode(piece)

        self.qk_layers = sorted({layer for layer, _ in ALIGNMENT_HEADS[size]})
        # Hindi and Urdu sound alike, and small models mix up their scripts. Knowing the language,
        # the tokens of the wrong script can simply be ruled out.
        arabic = [i for i, b in self.vocab.items() if i < self.eot and any(0xD8 <= c <= 0xDB for c in b)]
        deva = [i for i, b in self.vocab.items() if i < self.eot and (b"\xe0\xa4" in b or b"\xe0\xa5" in b)]
        self.wrong_script = {**{k: np.array(arabic) for k in ("hi", "mr", "ne", "sa")}, "ur": np.array(deva)}
        self._base_out = ["logits", "out_n_layer_self_k_cache", "out_n_layer_self_v_cache"]

    # ── features ─────────────────────────────────────────────────────────

    def log_mel(self, audio: np.ndarray) -> np.ndarray:
        """Whisper's log-mel, padded with silence to the 30 s window the model was trained on."""
        audio = np.pad(audio, (0, max(0, FRAMES_30S * HOP - len(audio))))[: FRAMES_30S * HOP]
        spec = np.abs(librosa.stft(audio, n_fft=N_FFT, hop_length=HOP, window="hann", pad_mode="reflect")) ** 2
        mel = self.mel_filters @ spec[:, :-1]
        log = np.log10(np.maximum(mel, 1e-10))
        log = np.maximum(log, log.max() - 8.0)
        return ((log + 4.0) / 4.0).astype(np.float32)[None]

    def encode(self, audio: np.ndarray):
        mel = self.log_mel(audio)
        k, v = self.encoder.run(None, {"mel": mel})
        return ort.OrtValue.ortvalue_from_numpy(k), ort.OrtValue.ortvalue_from_numpy(v)

    # ── decoding ─────────────────────────────────────────────────────────

    def _empty_cache(self, size: int = 64):
        shape = (self.n_layer, 1, min(size, self.n_ctx), self.n_state)
        return tuple(ort.OrtValue.ortvalue_from_numpy(np.zeros(shape, np.float32)) for _ in range(2))

    def _grow_cache(self, *cache):
        """Double the room for past tokens. Unused positions are zeros the decoder never reads."""
        have = cache[0].shape()[2]
        extra = min(have, self.n_ctx - have)
        pad = [(0, 0), (0, 0), (0, extra), (0, 0)]
        return tuple(ort.OrtValue.ortvalue_from_numpy(np.pad(c.numpy(), pad)) for c in cache)

    def _step(self, tokens, offset, cache, enc, outputs=None):
        feed = {
            "tokens": ort.OrtValue.ortvalue_from_numpy(np.array([tokens], np.int64)),
            "in_n_layer_self_k_cache": cache[0],
            "in_n_layer_self_v_cache": cache[1],
            "n_layer_cross_k": enc[0],
            "n_layer_cross_v": enc[1],
            "offset": ort.OrtValue.ortvalue_from_numpy(np.array([offset], np.int64)),
        }
        return self.decoder.run_with_ort_values(outputs or self._base_out, feed)

    def language_probs(self, enc) -> dict[str, float]:
        logits = self._step([self.sot], 0, self._empty_cache(), enc, ["logits"])[0].numpy()[0, -1]
        codes = list(self.lang_token)
        x = logits[[self.lang_token[c] for c in codes]].astype(np.float64)
        p = np.exp(x - x.max())
        p /= p.sum()
        return dict(zip(codes, p.tolist()))

    def _decode(self, enc, lang: str, task: str, temperature: float, max_tokens: int, rng):
        prompt = [self.sot, self.lang_token[lang], self.task_token[task], self.no_timestamps]
        logits, k, v = self._step(prompt, 0, self._empty_cache(), enc)
        logits = logits.numpy()[0]
        p0 = _softmax(logits[0])
        no_speech = float(p0[self.no_speech])
        row = logits[-1].copy()
        row[[self.blank, self.eot]] = -np.inf   # never start with a blank or an empty answer

        tokens: list[int] = []
        logprobs: list[float] = []
        offset = len(prompt)
        looped = False
        banned = self.suppress
        if task == "transcribe" and lang in self.wrong_script:
            banned = np.concatenate([banned, self.wrong_script[lang]])
        while True:
            row[banned] = -np.inf
            lp = _log_softmax(row)
            if temperature > 0:
                scaled = _softmax(row / temperature)
                nxt = int(rng.choice(len(scaled), p=scaled / scaled.sum()))
            else:
                nxt = int(row.argmax())
            logprobs.append(float(lp[nxt]))
            if nxt == self.eot:
                break
            tokens.append(nxt)
            if len(tokens) >= max_tokens:
                break
            cut = _repeats(tokens)
            if cut:
                tokens, logprobs = tokens[:cut], logprobs[:cut]
                looped = True
                break
            if offset + 1 > k.shape()[2]:
                k, v = self._grow_cache(k, v)
            out, k, v = self._step([nxt], offset, (k, v), enc)
            offset += 1
            row = out.numpy()[0, -1].copy()
        avg = float(np.mean(logprobs)) if logprobs else -9.0
        return tokens, logprobs, avg, no_speech, looped

    def transcribe_chunk(self, audio: np.ndarray, lang: str, task: str = "transcribe", enc=None,
                         words: bool = True) -> ChunkResult:
        """Transcribe up to 30 s of audio. Word times are relative to the start of `audio`."""
        if enc is None:
            enc = self.encode(audio)
        seconds = len(audio) / SR
        # Nobody speaks faster than about 8 tokens a second in space-delimited languages;
        # Indic scripts need several tokens per character, so leave them the full budget.
        budget = min(MAX_NEW_TOKENS, int(12 + seconds * (9 if lang == "en" or task == "translate" else 24)))
        rng = np.random.default_rng(0)
        best = None
        for temperature in (0.0, 0.2, 0.4, 0.7):
            tokens, logprobs, avg, no_speech, looped = self._decode(enc, lang, task, temperature, budget, rng)
            text = self.decode_text(tokens)
            comp = _compression(text)
            score = avg - (1.0 if looped or comp > 2.4 else 0.0)
            if best is None or score > best[0]:
                best = (score, tokens, logprobs, avg, no_speech, text, comp)
            if not looped and comp <= 2.4 and avg >= -1.0:
                break
            if no_speech > 0.6 and avg < -1.0:
                break
        _, tokens, logprobs, avg, no_speech, text, comp = best
        result = ChunkResult(text.strip(), [], avg, no_speech, comp)
        if (no_speech > 0.6 and avg < -0.8) or avg < -1.6 or not text.strip():
            result.text = ""
            return result
        if words and task == "transcribe":
            result.words = self._align(tokens, logprobs, enc, lang, seconds)
        return result

    # ── word timing ──────────────────────────────────────────────────────

    def _align(self, tokens, logprobs, enc, lang, seconds) -> list[Word]:
        head = [self.sot, self.lang_token[lang], self.task_token["transcribe"]]
        full = [*head, self.no_timestamps, *tokens, self.eot]
        names = [f"cross_qk_{layer}" for layer in self.qk_layers]
        outs = dict(zip(names, self._step(full, 0, self._empty_cache(len(full)), enc, names)))
        frames = max(1, min(1500, int(np.ceil(seconds / SECONDS_PER_AUDIO_TOKEN))))
        qk = np.stack([outs[f"cross_qk_{layer}"].numpy()[0, h, :, :frames] for layer, h in ALIGNMENT_HEADS[self.size]])
        qk = median_filter(qk.astype(np.float32), size=(1, 1, 7), mode="reflect")
        w = np.exp(qk - qk.max(-1, keepdims=True))
        w /= w.sum(-1, keepdims=True)
        w = (w - w.mean(-2, keepdims=True)) / (w.std(-2, keepdims=True) + 1e-8)
        matrix = w.mean(0)[len(head): -1]
        _, path = librosa.sequence.dtw(C=-matrix.astype(np.float64), step_sizes_sigma=np.array([[1, 1], [0, 1], [1, 0]]))
        path = path[::-1]
        first = np.concatenate([[True], np.diff(path[:, 0]) > 0])
        jumps = path[first, 1] * SECONDS_PER_AUDIO_TOKEN

        groups = self._split_words(tokens, lang)
        out: list[Word] = []
        pos = 0
        for text, count in groups:
            start = jumps[pos]
            end = jumps[pos + count] if pos + count < len(jumps) else seconds
            prob = float(np.exp(np.mean(logprobs[pos: pos + count]))) if count else 0.0
            out.append(Word(text, float(start), float(min(max(end, start), seconds)), prob))
            pos += count
        return _merge_punctuation(out)

    def _split_words(self, tokens, lang) -> list[tuple[str, int]]:
        """Group tokens into words. Bytes are joined until they form valid UTF-8 (needed for Indic scripts)."""
        units: list[tuple[str, int]] = []
        buf, count = b"", 0
        for t in tokens:
            buf += self.vocab.get(t, b"")
            count += 1
            try:
                text = buf.decode("utf-8")
            except UnicodeDecodeError:
                continue
            units.append((text, count))
            buf, count = b"", 0
        if count:
            units.append((buf.decode("utf-8", "ignore"), count))
        if lang in NO_SPACE_LANGS:
            return units
        words: list[tuple[str, int]] = []
        for text, n in units:
            punct = text.strip() and all(c in APPEND_PUNCT + PREPEND_PUNCT for c in text.strip())
            if not words or text.startswith(" ") or punct:
                words.append((text, n))
            else:
                words[-1] = (words[-1][0] + text, words[-1][1] + n)
        return words

    def decode_text(self, tokens) -> str:
        return b"".join(self.vocab.get(t, b"") for t in tokens if t < self.eot).decode("utf-8", "ignore")


def _softmax(x: np.ndarray) -> np.ndarray:
    x = x.astype(np.float64)
    e = np.exp(x - x.max())
    return e / e.sum()


def _log_softmax(x: np.ndarray) -> np.ndarray:
    x = x.astype(np.float64)
    m = x.max()
    return x - m - np.log(np.exp(x - m).sum())


def _compression(text: str) -> float:
    """How repetitive the text is. One byte per letter in every script: in UTF-8 each Devanagari letter
    starts with the same two bytes, which makes perfectly good Hindi look like a repetition loop."""
    raw = bytes(ord(c) & 0xFF for c in text)
    return len(raw) / len(zlib.compress(raw)) if raw else 0.0


def _repeats(tokens: list[int]) -> int:
    """If the tail is one phrase repeated over and over, return the length to keep (one copy)."""
    n = len(tokens)
    for size in range(1, 25):
        times = 8 if size == 1 else 5 if size < 4 else 4
        if n < size * times:
            continue
        tail = tokens[-size:]
        if all(tokens[n - size * (i + 1): n - size * i] == tail for i in range(times)):
            return n - size * (times - 1)
    return 0


def _merge_punctuation(words: list[Word]) -> list[Word]:
    """Attach punctuation to the neighbouring word so it never appears as a word of its own."""
    out: list[Word] = []
    carry = ""
    carry_start = None
    for w in words:
        bare = w.text.strip()
        if not bare:
            continue
        only_punct = not re.search(r"\w", bare, re.UNICODE)
        if only_punct and all(c in APPEND_PUNCT or not c.isalnum() for c in bare) and out and not w.text.startswith(" "):
            out[-1].text += bare
            continue
        if only_punct and bare in PREPEND_PUNCT:
            carry, carry_start = bare, w.start
            continue
        if only_punct and out:
            out[-1].text += bare
            continue
        text = carry + bare
        start = w.start if carry_start is None else min(carry_start, w.start)
        carry, carry_start = "", None
        out.append(Word(text, start, w.end, w.prob))
    return out
