"""
Model registry: what each model is, where it comes from, and how it is installed.

All archives are public GitHub release assets, so nothing here needs a Hugging Face
token. Files are streamed to a temp file, checksummed, then moved into place, so an
interrupted download can never leave a half-written model behind.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import tempfile
import threading
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from utils.errors import ModelError
from utils.logger import get_logger

logger = get_logger(__name__)

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    kind: str                      # asr | segmentation | embedding | denoise | emotion
    label: str
    url: str
    sha256: str
    download_mb: int
    files: dict[str, str]          # name we store -> member name inside the archive ("" = the file itself)
    license: str
    note: str = ""
    required: bool = False
    meta: dict = field(default_factory=dict)


def _whisper(size: str, label: str, sha: str, mb: int, note: str, required: bool = False, **meta) -> ModelSpec:
    root = f"sherpa-onnx-whisper-{size}"
    return ModelSpec(
        key=f"whisper-{size}", kind="asr", label=label, required=required, download_mb=mb, note=note,
        url=f"{BASE}/asr-models/{root}.tar.bz2", sha256=sha, license="MIT (OpenAI Whisper)",
        files={
            "encoder.onnx": f"{root}/{size}-encoder.int8.onnx",
            "decoder.onnx": f"{root}/{size}-decoder.int8.onnx",
            "tokens.txt": f"{root}/{size}-tokens.txt",
        },
        meta={"size": size, **meta},
    )


SPECS: dict[str, ModelSpec] = {
    s.key: s
    for s in [
        _whisper("tiny", "Whisper tiny", "c46116994e539aa165266d96b325252728429c12535eb9d8b6a2b10f129e66b1", 111, "Fastest, lowest accuracy"),
        _whisper("base", "Whisper base", "911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de", 198, "Good speed and accuracy for clear English"),
        _whisper("small", "Whisper small", "486a46afbb7ba798507190ffe02fea2dd726049af212e774537efac6afb210a6", 610, "Better on accents, noise and Indian languages", required=True),
        _whisper("turbo", "Whisper large-v3-turbo", "b11acbbcd660b44a8e0df33724feb5aaa709cf65668f2823d59f656312544f22", 538, "Best accuracy, needs about 4 GB of free memory"),
        ModelSpec(
            key="pyannote-segmentation-3.0", kind="segmentation", label="pyannote segmentation 3.0", required=True,
            url=f"{BASE}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
            sha256="24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488", download_mb=7, license="MIT (pyannote.audio)",
            files={"model.onnx": "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"},
            note="Finds speech, speaker changes and overlapping speech",
        ),
        ModelSpec(
            key="wespeaker-resnet34-lm", kind="embedding", label="WeSpeaker ResNet34-LM", required=True,
            url=f"{BASE}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
            sha256="ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b", download_mb=25, license="CC BY 4.0 (WeSpeaker, VoxCeleb)",
            files={"model.onnx": ""}, note="Turns a voice into a 256-number voiceprint",
        ),
        ModelSpec(
            key="gtcrn", kind="denoise", label="GTCRN speech enhancement", required=True,
            url=f"{BASE}/speech-enhancement-models/gtcrn_simple.onnx",
            sha256="e77603ac0c23dac3227dd2d7135b3a585cbee2679048aecfa886657d3ae1b534", download_mb=1, license="MIT (GTCRN)",
            files={"model.onnx": ""}, note="Removes background noise",
        ),
        ModelSpec(
            key="sensevoice", kind="emotion", label="SenseVoice small", required=True,
            url=f"{BASE}/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
            sha256="7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e", download_mb=156, license="FunASR Model License (Alibaba)",
            files={
                "model.onnx": "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/model.int8.onnx",
                "tokens.txt": "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/tokens.txt",
            },
            note="Estimates the tone of voice",
        ),
    ]
}


class ModelStore:
    """Looks in the read-only folder baked into the image first, then in the writable data folder."""

    def __init__(self, roots: list[Path], writable: Path):
        self.roots = [Path(r) for r in roots]
        self.writable = Path(writable)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self.progress: dict[str, float] = {}
        self.errors: dict[str, str] = {}

    def path(self, key: str) -> Path | None:
        spec = SPECS[key]
        for root in [*self.roots, self.writable]:
            d = root / key
            if (d / ".ok").exists() and all((d / f).exists() for f in spec.files):
                return d
        return None

    def installed(self, key: str) -> bool:
        return self.path(key) is not None

    def ensure(self, key: str, on_progress: Callable[[float], None] | None = None) -> Path:
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            found = self.path(key)
            if found:
                return found
            self.errors.pop(key, None)
            self.progress[key] = 0.0
            try:
                return self._install(SPECS[key], on_progress)
            except Exception as exc:
                self.errors[key] = str(exc)
                raise ModelError(f"Could not download {SPECS[key].label}: {exc}") from exc
            finally:
                self.progress.pop(key, None)

    def _install(self, spec: ModelSpec, on_progress) -> Path:
        target = self.writable / spec.key
        self.writable.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=f".{spec.key}-", dir=self.writable))
        try:
            archive = tmp / "download"
            logger.info(f"Downloading {spec.label} ({spec.download_mb} MB)")
            digest = hashlib.sha256()
            req = urllib.request.Request(spec.url, headers={"User-Agent": "speechforge"})
            with urllib.request.urlopen(req, timeout=60) as r, open(archive, "wb") as out:
                total = int(r.headers.get("Content-Length") or spec.download_mb * 1024 * 1024)
                done = 0
                while chunk := r.read(1 << 20):
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    frac = min(done / total, 1.0)
                    self.progress[spec.key] = frac
                    if on_progress:
                        on_progress(frac)
            if digest.hexdigest() != spec.sha256:
                raise ModelError("checksum mismatch, the download is corrupted. Try again")

            out_dir = tmp / "out"
            out_dir.mkdir()
            members = {m: n for n, m in spec.files.items() if m}
            if members:
                with tarfile.open(archive, "r|bz2") as tar:
                    for m in tar:
                        name = m.name.removeprefix("./")
                        if name in members and m.isfile():
                            with open(out_dir / members[name], "wb") as fh:
                                shutil.copyfileobj(tar.extractfile(m), fh)
                        if all((out_dir / n).exists() for n in spec.files):
                            break
            else:
                shutil.move(archive, out_dir / next(iter(spec.files)))
            missing = [f for f in spec.files if not (out_dir / f).exists()]
            if missing:
                raise ModelError(f"archive is missing {', '.join(missing)}")

            if spec.kind == "asr":
                expose_alignment(out_dir / "decoder.onnx", spec.meta["size"])

            (out_dir / ".ok").write_text(spec.sha256)
            if target.exists():
                shutil.rmtree(target)
            os.replace(out_dir, target)
            logger.info(f"Installed {spec.label}")
            return target
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def expose_alignment(decoder: Path, size: str) -> None:
    """
    The published decoder keeps its cross-attention scores internal. Word timing needs
    them, so add the scores of the layers that hold alignment heads as extra outputs.
    The graph alternates self-attention and cross-attention, one Softmax each.

    It also ships with a fixed 448-token self-attention cache that is copied on every
    step. Making that axis dynamic lets the decoder start small and grow the cache,
    which gives bit-identical output and roughly halves the time per token on Whisper small.
    """
    import onnx
    from engine.whisper_onnx import ALIGNMENT_HEADS

    model = onnx.load(str(decoder))
    softmax = [n for n in model.graph.node if n.op_type == "Softmax"]
    cross = softmax[1::2]
    for layer in sorted({l for l, _ in ALIGNMENT_HEADS[size]}):
        tensor = cross[layer].input[0]
        model.graph.node.append(onnx.helper.make_node("Identity", [tensor], [f"cross_qk_{layer}"]))
        model.graph.output.append(onnx.helper.make_tensor_value_info(f"cross_qk_{layer}", onnx.TensorProto.FLOAT, None))
    for value in [*model.graph.input, *model.graph.output]:
        if "self" in value.name:
            value.type.tensor_type.shape.dim[2].dim_param = "n_ctx"
    onnx.save(model, str(decoder))
