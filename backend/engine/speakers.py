"""
Speaker models: who is talking, frame by frame, and what each voice sounds like.

Diarizer follows the pyannote 3.x recipe on ONNX Runtime:

  1. slide a 10 s window over the audio and let the segmentation network mark up to three
     local speakers per frame, including overlapping speech
  2. compute a voiceprint for every (window, local speaker) pair from its clean frames
  3. cluster the voiceprints so local speakers become global ones
  4. overlap-add the windows and keep, per frame, as many speakers as were counted there
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import sherpa_onnx
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.optimize import linear_sum_assignment

from engine.runtime import session, threads

SR = 16_000
WINDOW = 10 * SR
FRAME_SHIFT = 270                 # samples between output frames of the segmentation network
FRAME_OFFSET = 991 // 2           # centre of the first frame's receptive field
FRAME_S = FRAME_SHIFT / SR
# Powerset classes: silence, one of three speakers, or a pair of them.
POWERSET = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 0], [1, 0, 1], [0, 1, 1]], np.float32)


@dataclass
class Turn:
    start: float
    end: float
    speaker: int

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class Diarization:
    turns: list[Turn]
    centroids: np.ndarray                 # one unit-length voiceprint per speaker
    speech_ratio: float = 0.0
    overlap_s: float = 0.0
    speech: list[tuple[float, float]] = field(default_factory=list)


class Embedder:
    """WeSpeaker ResNet34 voiceprints, normalised to unit length."""

    def __init__(self, model_dir: Path):
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(model_dir / "model.onnx"), num_threads=threads(), debug=False)
        self._ex = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        self.dim = self._ex.dim

    def __call__(self, audio: np.ndarray) -> np.ndarray:
        stream = self._ex.create_stream()
        stream.accept_waveform(SR, np.asarray(audio, np.float32))
        stream.input_finished()
        v = np.asarray(self._ex.compute(stream), np.float32)
        return v / (np.linalg.norm(v) + 1e-9)


class Diarizer:
    def __init__(self, seg_dir: Path, embedder: Embedder):
        self.net = session(seg_dir / "model.onnx")
        self.embed = embedder

    def __call__(self, audio: np.ndarray, num_speakers: int | None = None,
                 threshold: float = 0.70,
                 progress: Callable[[float], None] | None = None) -> Diarization:
        tick = progress or (lambda _: None)
        total_s = len(audio) / SR
        step = int((1.0 if total_s <= 180 else 2.0 if total_s <= 1500 else 2.5) * SR)
        starts = list(range(0, max(1, len(audio) - WINDOW + step), step)) if len(audio) > WINDOW else [0]

        # 1. local segmentation
        local: list[np.ndarray] = []
        batch = 8
        for i in range(0, len(starts), batch):
            crops = [np.pad(c, (0, WINDOW - len(c))) for c in (audio[s: s + WINDOW] for s in starts[i: i + batch])]
            out = self.net.run(None, {"x": np.stack(crops)[:, None].astype(np.float32)})[0]
            local.extend(POWERSET[out.argmax(-1)])
            tick(0.3 * min(1.0, (i + batch) / len(starts)))
        n_local = local[0].shape[0]
        frames = int(np.ceil(len(audio) / FRAME_SHIFT))
        at = [int(round(s / FRAME_SHIFT)) for s in starts]

        # how many people speak in each frame, averaged over the windows that saw it
        count = np.zeros(frames + n_local, np.float32)
        seen = np.zeros(frames + n_local, np.float32)
        for a, seg in zip(at, local):
            count[a: a + n_local] += seg.sum(1)
            seen[a: a + n_local] += 1
        count = np.rint(count / np.maximum(seen, 1))[:frames].astype(int)
        if not count.any():
            return Diarization([], np.zeros((0, self.embed.dim), np.float32))

        # 2. voiceprints
        keys: list[tuple[int, int]] = []
        vecs: list[np.ndarray] = []
        weight: list[float] = []
        for w, (s, seg) in enumerate(zip(starts, local)):
            solo = seg * (seg.sum(1, keepdims=True) == 1)
            for spk in range(3):
                active = seg[:, spk]
                if active.sum() * FRAME_S < 0.25:
                    continue
                mask = solo[:, spk] if solo[:, spk].sum() * FRAME_S >= 0.5 else active
                clip = _gather(audio, s, mask)
                if len(clip) < SR // 4:
                    continue
                keys.append((w, spk))
                vecs.append(self.embed(clip))
                weight.append(len(clip) / SR)
            tick(0.3 + 0.65 * (w + 1) / len(starts))
        if not vecs:
            return Diarization([], np.zeros((0, self.embed.dim), np.float32))
        X, W = np.stack(vecs), np.array(weight)

        # 3. clustering
        labels, centroids = cluster(X, W, keys, num_speakers, threshold, overlap=WINDOW / step)

        # 4. reconstruction
        k = len(centroids)
        score = np.zeros((frames + n_local, k), np.float32)
        by_window: dict[int, list[tuple[int, int]]] = {}
        for (w, spk), lab in zip(keys, labels):
            by_window.setdefault(w, []).append((spk, lab))
        for w, pairs in by_window.items():
            act = np.zeros((n_local, k), np.float32)
            for spk, lab in pairs:
                act[:, lab] = np.maximum(act[:, lab], local[w][:, spk])
            score[at[w]: at[w] + n_local] += act
        score = score[:frames]
        order = np.argsort(-score, axis=1)
        active = np.zeros((frames, k), bool)
        for rank in range(min(k, 2)):
            pick = (count > rank) & (score[np.arange(frames), order[:, rank]] > 0)
            active[np.flatnonzero(pick), order[pick, rank]] = True

        turns = _to_turns(active, total_s)
        used = sorted({t.speaker for t in turns}, key=lambda s: min(t.start for t in turns if t.speaker == s))
        remap = {s: i for i, s in enumerate(used)}
        for t in turns:
            t.speaker = remap[t.speaker]
        turns.sort(key=lambda t: (t.start, t.end))
        any_speech = active.any(1)
        tick(1.0)
        return Diarization(
            turns, centroids[used] if used else centroids[:0],
            speech_ratio=float(any_speech.mean()),
            overlap_s=float((active.sum(1) > 1).sum() * FRAME_S),
            speech=_runs(any_speech, total_s, min_on=0.1, min_off=0.25),
        )


def cluster(X: np.ndarray, W: np.ndarray, keys, num_speakers: int | None, threshold: float,
            overlap: float = 10.0):
    """
    Agglomerative clustering of voiceprints.

    Voiceprints from very short clips are unreliable, so clusters are formed from clips of a
    second or more and the short ones are assigned afterwards. Two local speakers of the same
    window are different people by construction, so they may not share a label.
    """
    strong = np.flatnonzero(W >= 1.0)
    if len(strong) < 2:
        strong = np.arange(len(X))
    # Thin out very long recordings: linkage is quadratic in memory.
    if len(strong) > 4000:
        strong = strong[np.linspace(0, len(strong) - 1, 4000).astype(int)]
    S = X[strong]
    if len(S) == 1:
        lab = np.array([0])
    else:
        tree = linkage(S, method="centroid", metric="euclidean")
        # centroid linkage is not monotonic; make the heights usable for a flat cut
        tree[:, 2] = np.maximum.accumulate(tree[:, 2])
        lab = fcluster(tree, threshold, criterion="distance") - 1
        lab = _regroup(S, W[strong] / overlap, lab, num_speakers)
    ids = np.unique(lab)
    centroids = np.stack([_centroid(S[lab == i], W[strong][lab == i]) for i in ids])

    labels = np.zeros(len(X), int)
    sims = X @ centroids.T
    by_window: dict[int, list[int]] = {}
    for i, (w, _) in enumerate(keys):
        by_window.setdefault(w, []).append(i)
    for idx in by_window.values():
        sub = sims[idx]
        if len(idx) <= len(ids):
            r, c = linear_sum_assignment(-sub)
            for a, b in zip(r, c):
                labels[idx[a]] = b
        else:
            labels[idx] = sub.argmax(1)
    return labels, centroids


def _centroid(v: np.ndarray, w: np.ndarray) -> np.ndarray:
    c = (v * w[:, None]).sum(0)
    return c / (np.linalg.norm(c) + 1e-9)


# Two clusters this similar are one person. On real test pairs, different voices never passed 0.47.
SAME_VOICE = 0.55
SAME_VOICE_SHORT = 0.42      # for clusters with only a few seconds of speech, whose voiceprints drift
SHORT_CLUSTER_S = 4.0
NOISE_CLUSTER_S = 0.6


def _regroup(S, W, lab, num_speakers):
    """Join clusters that belong to one voice, and honour a known speaker count. W is seconds of speech."""
    lab = lab.copy()
    if num_speakers and len(np.unique(lab)) < num_speakers <= len(S):
        return fcluster(linkage(S, method="ward"), num_speakers, criterion="maxclust") - 1
    while True:
        ids = np.unique(lab)
        if len(ids) == 1 or (num_speakers and len(ids) <= num_speakers):
            return lab
        mass = np.array([W[lab == i].sum() for i in ids])
        C = np.stack([_centroid(S[lab == i], W[lab == i]) for i in ids])
        sim = C @ C.T
        np.fill_diagonal(sim, -9)
        light = np.minimum(mass[:, None], mass[None])
        need = np.where(light < NOISE_CLUSTER_S, -1.0, np.where(light < SHORT_CLUSTER_S, SAME_VOICE_SHORT, SAME_VOICE))
        margin = sim if num_speakers else sim - need
        a, b = np.unravel_index(int(margin.argmax()), margin.shape)
        if not num_speakers and margin[a, b] < 0:
            return lab
        keep, drop = (a, b) if mass[a] >= mass[b] else (b, a)
        lab[lab == ids[drop]] = ids[keep]


def _gather(audio: np.ndarray, start: int, mask: np.ndarray) -> np.ndarray:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask, [0]])))
    parts = [audio[start + a * FRAME_SHIFT: start + b * FRAME_SHIFT] for a, b in zip(edges[::2], edges[1::2])]
    return np.concatenate(parts) if parts else audio[:0]


def _runs(active: np.ndarray, total_s: float, min_on: float, min_off: float) -> list[tuple[float, float]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], active.astype(int), [0]])))
    to_s = lambda f: float(min(total_s, (f * FRAME_SHIFT + FRAME_OFFSET) / SR))
    runs: list[list[float]] = []
    for a, b in zip(edges[::2], edges[1::2]):
        s, e = (0.0 if a == 0 else to_s(a - 0.5)), to_s(b - 0.5)
        if runs and s - runs[-1][1] < min_off:
            runs[-1][1] = e
        else:
            runs.append([s, e])
    return [(round(s, 3), round(e, 3)) for s, e in runs if e - s >= min_on]


def _to_turns(active: np.ndarray, total_s: float) -> list[Turn]:
    return [Turn(s, e, k) for k in range(active.shape[1]) for s, e in _runs(active[:, k], total_s, 0.15, 0.25)]
