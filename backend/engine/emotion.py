"""
Tone of voice with SenseVoice. The network emits four tag tokens before the transcript;
the second one is the emotion. Reading its logits directly gives a probability per label.
"""

from __future__ import annotations

from pathlib import Path

import kaldi_native_fbank as knf
import numpy as np

from engine.runtime import session

SR = 16_000
LABELS = {"<|HAPPY|>": "happy", "<|SAD|>": "sad", "<|ANGRY|>": "angry", "<|NEUTRAL|>": "neutral",
          "<|FEARFUL|>": "fearful", "<|DISGUSTED|>": "disgusted", "<|SURPRISED|>": "surprised"}


class EmotionModel:
    def __init__(self, model_dir: Path):
        self.net = session(model_dir / "model.onnx")
        meta = self.net.get_modelmeta().custom_metadata_map
        self.lfr_m, self.lfr_n = int(meta["lfr_window_size"]), int(meta["lfr_window_shift"])
        self.neg_mean = np.array([float(x) for x in meta["neg_mean"].split(",")], np.float32)
        self.inv_std = np.array([float(x) for x in meta["inv_stddev"].split(",")], np.float32)
        self.lang_auto = int(meta.get("lang_auto", 0))
        self.no_itn = int(meta.get("without_itn", 15))
        ids = {}
        for line in (model_dir / "tokens.txt").read_text(encoding="utf-8").splitlines():
            piece, _, idx = line.rpartition(" ")
            if piece in LABELS:
                ids[LABELS[piece]] = int(idx)
        self.labels = list(ids)
        self.ids = np.array([ids[k] for k in self.labels])

    def __call__(self, audio: np.ndarray) -> tuple[str, float, dict[str, float]]:
        x = self._features(audio[: 20 * SR])
        logits = self.net.run(None, {
            "x": x[None], "x_length": np.array([x.shape[0]], np.int32),
            "language": np.array([self.lang_auto], np.int32), "text_norm": np.array([self.no_itn], np.int32)})[0]
        z = logits[0, 1, self.ids].astype(np.float64)
        p = np.exp(z - z.max())
        p /= p.sum()
        scores = {k: round(float(v), 4) for k, v in zip(self.labels, p)}
        top = max(scores, key=scores.get)
        return top, scores[top], scores

    def _features(self, audio: np.ndarray) -> np.ndarray:
        opts = knf.FbankOptions()
        opts.frame_opts.dither = 0
        opts.frame_opts.snip_edges = False
        opts.frame_opts.window_type = "hamming"
        opts.frame_opts.samp_freq = SR
        opts.mel_opts.num_bins = 80
        fb = knf.OnlineFbank(opts)
        fb.accept_waveform(SR, (np.asarray(audio, np.float32) * 32768).tolist())
        fb.input_finished()
        f = np.stack([fb.get_frame(i) for i in range(fb.num_frames_ready)])
        left = (self.lfr_m - 1) // 2
        f = np.concatenate([np.repeat(f[:1], left, 0), f, np.repeat(f[-1:], self.lfr_m, 0)])
        n = max(1, (len(f) - left - self.lfr_m) // self.lfr_n + 1)
        x = np.stack([f[i * self.lfr_n: i * self.lfr_n + self.lfr_m].reshape(-1) for i in range(n)])
        return ((x + self.neg_mean) * self.inv_std).astype(np.float32)
