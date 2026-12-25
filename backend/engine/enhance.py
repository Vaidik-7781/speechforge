"""Neural noise reduction (GTCRN) and a simple signal-to-noise estimate that decides when to use it."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import sherpa_onnx

from engine.runtime import threads

SR = 16_000


class Denoiser:
    def __init__(self, model_dir: Path):
        self._net = sherpa_onnx.OfflineSpeechDenoiser(sherpa_onnx.OfflineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=str(model_dir / "model.onnx")),
                num_threads=threads(), debug=False)))

    def __call__(self, audio: np.ndarray, progress=None) -> np.ndarray:
        """Process in 30 s blocks with a 1 s cross-fade so long files keep a flat memory profile."""
        block, fade = 30 * SR, SR
        if len(audio) <= block + fade:
            return self._run(audio)
        out = np.zeros(len(audio), np.float32)
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        pos = 0
        while pos < len(audio):
            seg = self._run(audio[pos: pos + block + fade])
            if pos:
                seg[:fade] *= ramp[: len(seg[:fade])]
            if pos + block + fade < len(audio):
                seg[-fade:] *= ramp[::-1]
            out[pos: pos + len(seg)] += seg
            pos += block
            if progress:
                progress(min(1.0, pos / len(audio)))
            if pos + fade >= len(audio):
                break
        return out

    def _run(self, x: np.ndarray) -> np.ndarray:
        y = np.asarray(self._net.run(np.ascontiguousarray(x, np.float32), SR).samples, np.float32)
        return np.pad(y, (0, max(0, len(x) - len(y))))[: len(x)]


def estimate_snr(audio: np.ndarray) -> float:
    """Loud frames against quiet frames, in dB. Clean close-mic speech lands above 30, a busy room under 15."""
    n = 400
    usable = len(audio) // n * n
    if usable < n * 20:
        return 60.0
    e = np.sqrt((audio[:usable].reshape(-1, n) ** 2).mean(1)) + 1e-7
    # Digital silence would hide real noise, so ignore frames that are exactly empty.
    e = e[e > 3e-6]
    if len(e) < 20:
        return 60.0
    return float(20 * np.log10(np.percentile(e, 90) / np.percentile(e, 10)))
