"""
The processing queue: one background thread, one recording at a time, because the models already use
every core. The queue lives in the database, so it survives a restart, and finished stages are kept
in the recording's folder, so an interrupted job continues where it stopped.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

import config
from db import Profile, Recording, Segment, SessionLocal, Speaker, log, now
from engine.registry import SPECS, ModelStore
from engine.whisper_onnx import Word
from pipeline import audio as av
from pipeline.acquire import fetch_link
from pipeline.align import assign_speakers, build_segments, refine_turns
from pipeline.identify import Match, identify
from pipeline.preprocess import SR, prepare, waveform
from pipeline.transcribe import Transcript, transcribe
from search import index
from security import SealedFile, encrypt_file, open_vector, seal_vector
from utils.errors import DiarizationError, JobCancelled, ModelError, SpeechForgeError
from utils.logger import get_logger

logger = get_logger(__name__)
store = ModelStore([config.MODELS_DIR], config.DATA_DIR / "models")

# key, label for people, share of the progress bar
STAGES = [
    ("acquire", "Getting the audio", 0.03),
    ("clean", "Cleaning the audio", 0.10),
    ("speakers", "Separating the speakers", 0.27),
    ("words", "Writing down the words", 0.42),
    ("match", "Matching known voices", 0.02),
    ("tone", "Reading the tone of voice", 0.10),
    ("translate", "Translating to English", 0.06),
]


def folder(rec_id: str) -> Path:
    return config.DATA_DIR / "recordings" / rec_id


# ── models, loaded once and shared ───────────────────────────────────────

_model_lock = threading.RLock()


@lru_cache(maxsize=1)
def _asr(key: str):
    from engine.whisper_onnx import WhisperONNX
    return WhisperONNX(store.ensure(key), SPECS[key].meta["size"])


@lru_cache(maxsize=None)
def _embedder():
    from engine.speakers import Embedder
    return Embedder(store.ensure("wespeaker-resnet34-lm"))


@lru_cache(maxsize=None)
def _diarizer():
    from engine.speakers import Diarizer
    return Diarizer(store.ensure("pyannote-segmentation-3.0"), _embedder())


@lru_cache(maxsize=None)
def _denoiser():
    from engine.enhance import Denoiser
    return Denoiser(store.ensure("gtcrn"))


@lru_cache(maxsize=None)
def _tone():
    from engine.emotion import EmotionModel
    return EmotionModel(store.ensure("sensevoice"))


def with_model(loader, *args):
    with _model_lock:
        return loader(*args)


def asr_key(size: str | None) -> str:
    key = f"whisper-{size or config.DEFAULT_ASR}"
    if key not in SPECS:
        raise ModelError(f"Unknown Whisper model '{size}'.")
    return key


def voiceprint(samples: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Voiceprint of a single-person clip: (vector, seconds of speech, SNR). Refuses clips with two people."""
    from pipeline.preprocess import _HIGHPASS, level
    from engine.enhance import estimate_snr
    from scipy.signal import sosfiltfilt

    if len(samples) < SR:
        raise SpeechForgeError("The sample is shorter than one second.")
    x = sosfiltfilt(_HIGHPASS, samples - samples.mean()).astype(np.float32)
    snr = estimate_snr(x)
    x = level(x)
    with _model_lock:
        d = _diarizer()(x)
        if not d.turns:
            raise SpeechForgeError("No speech was found in the sample.")
        talk = np.zeros(len(d.centroids))
        for t in d.turns:
            talk[t.speaker] += t.duration
        main = int(talk.argmax())
        if len(talk) > 1 and talk.sum() - talk[main] > max(1.5, 0.15 * talk.sum()):
            raise SpeechForgeError("More than one voice was heard in the sample. Use a clip where only this person speaks.")
        if talk[main] < 3:
            raise SpeechForgeError(f"Only {talk[main]:.0f} seconds of speech were found. Speak for at least 3 seconds, ideally 15 or more.")
        speech = np.concatenate([x[int(t.start * SR): int(t.end * SR)] for t in d.turns if t.speaker == main])
        return _embedder()(speech[: 60 * SR]), float(talk[main]), float(snr)


# ── the queue ────────────────────────────────────────────────────────────


class Worker:
    def __init__(self):
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._cancelled: set[str] = set()
        self.current: str | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with SessionLocal() as db:
            stuck = db.query(Recording).filter_by(status="running").all()
            for r in stuck:
                r.status = "queued"
                logger.info(f"Resuming {r.id} after a restart")
            db.commit()
        self._thread = threading.Thread(target=self._loop, name="pipeline", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)

    def notify(self) -> None:
        self._wake.set()

    def cancel(self, rec_id: str) -> None:
        self._cancelled.add(rec_id)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with SessionLocal() as db:
                nxt = db.query(Recording).filter_by(status="queued").order_by(Recording.created_at).first()
                rec_id = nxt.id if nxt else None
            if not rec_id:
                self._wake.wait(3)
                self._wake.clear()
                continue
            self.current = rec_id
            self._cancelled.discard(rec_id)
            try:
                Job(rec_id, self).run()
            except JobCancelled:
                if not self._stop.is_set():
                    logger.info(f"{rec_id} was stopped")
                    self._finish(rec_id, "failed", "Processing was stopped.")
            except SpeechForgeError as exc:
                logger.warning(f"{rec_id} failed: {exc}")
                self._finish(rec_id, "failed", str(exc))
            except MemoryError:
                logger.error(f"{rec_id} ran out of memory")
                self._finish(rec_id, "failed", "The computer ran out of memory. Try a smaller Whisper model or a shorter recording.")
            except Exception:
                logger.exception(f"{rec_id} failed")
                self._finish(rec_id, "failed", "Something unexpected went wrong. The details are in the server log.")
            finally:
                self.current = None
                self._cancelled.discard(rec_id)

    @staticmethod
    def _finish(rec_id: str, status: str, error: str | None) -> None:
        with SessionLocal() as db:
            r = db.get(Recording, rec_id)
            if r:
                r.status, r.error, r.finished_at = status, error, now()
                db.commit()


class Job:
    def __init__(self, rec_id: str, worker: Worker):
        self.id = rec_id
        self.worker = worker
        self.dir = folder(rec_id)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.base = 0.0
        self.weight = 0.0
        self._last = 0.0
        with SessionLocal() as db:
            r = db.get(Recording, rec_id)
            if not r:
                raise JobCancelled()
            self.user_id, self.opts, self.kind, self.source = r.user_id, dict(r.options or {}), r.kind, r.source
            self.stages = [s for s in (r.stages or []) if self._has(s["key"])]
            r.status, r.error, r.progress = "running", None, 0.0
            r.stages = self.stages
            db.commit()

    # ── bookkeeping ──────────────────────────────────────────────────────

    def _update(self, **values) -> None:
        with SessionLocal() as db:
            r = db.get(Recording, self.id)
            if not r:
                raise JobCancelled()
            for k, v in values.items():
                setattr(r, k, v)
            db.commit()

    def check(self) -> None:
        if self.id in self.worker._cancelled or self.worker._stop.is_set():
            raise JobCancelled()

    def tick(self, frac: float) -> None:
        self.check()
        if time.time() - self._last > 0.7:
            self._last = time.time()
            self._update(progress=round(self.base + self.weight * min(1.0, frac), 4))

    def stage(self, key: str):
        self.check()
        order = [s[0] for s in STAGES]
        self.base = sum(w for _, _, w in STAGES[: order.index(key)])
        self.weight = STAGES[order.index(key)][2]
        self._update(stage=key, progress=round(self.base, 4))
        return _Timer(self, key)

    # Checkpoints hold transcript text and voiceprints, so they are encrypted like the audio.
    def _has(self, key: str) -> bool:
        return (self.dir / f"{key}.ckpt").exists()

    def _save(self, key: str, **arrays) -> None:
        with tempfile.NamedTemporaryFile(suffix=".npz", dir=self.dir, delete=False) as f:
            np.savez(f, **arrays)
        try:
            encrypt_file(Path(f.name), self.dir / f"{key}.ckpt")
        finally:
            Path(f.name).unlink(missing_ok=True)

    def _load(self, key: str) -> dict:
        import io
        buf = io.BytesIO()
        SealedFile(self.dir / f"{key}.ckpt").copy_to(buf)
        buf.seek(0)
        with np.load(buf, allow_pickle=False) as z:
            return {k: z[k] for k in z.files}

    # ── the pipeline ─────────────────────────────────────────────────────

    def run(self) -> None:
        t0 = time.time()
        key = asr_key(self.opts.get("model"))
        speech, asr, clean = self._audio()
        diar = self._speakers(speech)
        script = self._words(key, asr, diar)

        labels = assign_speakers(script.words, diar.turns)
        segments = build_segments(script.words, labels, diar.turns, script.language)
        with self.stage("match"):
            matches = self._match(diar.centroids)
        tones = self._tones(speech, segments)
        translations = self._translate(key, asr, segments, script.language)
        self.check()
        turns = refine_turns(script.words, labels, [[round(t.start, 3), round(t.end, 3), t.speaker] for t in diar.turns])
        self._store(diar, turns, script, segments, matches, tones, translations)
        for f in self.dir.glob("*.ckpt"):
            f.unlink()
        logger.info(f"{self.id} done: {len(speech) / SR:.0f}s of audio in {time.time() - t0:.0f}s, "
                    f"{len(diar.centroids)} speakers, {len(segments)} sentences")

    def _audio(self):
        sealed = self.dir / "audio.flac.sf"
        with tempfile.TemporaryDirectory(prefix="speechforge-") as tmp_name:
            tmp = Path(tmp_name)
            with self.stage("acquire"):
                if sealed.exists():                          # reprocessing, or resuming after a restart
                    with open(tmp / "audio.flac", "wb") as f:
                        SealedFile(sealed).copy_to(f)
                    raw, src = av.decode(tmp / "audio.flac"), None
                else:
                    uploads = list(self.dir.glob("upload.*"))
                    if uploads:
                        src = uploads[0]
                    elif self.kind == "link":
                        src, title = fetch_link(self.source, tmp)
                        if title and not self.opts.get("title_set"):
                            self._update(title=title)
                    else:
                        raise SpeechForgeError("The original audio is no longer available. Upload it again.")
                    info = av.probe(src)
                    limit = config.MAX_MINUTES * 60
                    if (info["duration"] or 0) > limit + 1:
                        raise SpeechForgeError(f"The recording is longer than the {config.MAX_MINUTES}-minute limit.")
                    raw = av.decode(src, limit + 5)
                    if len(raw) / SR > limit + 1:
                        raise SpeechForgeError(f"The recording is longer than the {config.MAX_MINUTES}-minute limit.")
                    self._update(audio={**info, "duration": None}, duration=round(len(raw) / SR, 3))
                self.check()
            with self.stage("clean"):
                p = prepare(raw, with_model(_denoiser), self.opts.get("noise", "auto"), lambda f: self.tick(0.7 * f))
                if not sealed.exists():
                    av.encode_original(src, tmp / "play.m4a")
                    av.encode(raw, tmp / "audio.flac", "flac")
                    encrypt_file(tmp / "play.m4a", self.dir / "play.m4a.sf")
                    encrypt_file(tmp / "audio.flac", sealed)
                    for u in self.dir.glob("upload.*"):
                        u.unlink()                           # only encrypted copies stay on disk
                if not (self.dir / "clean.m4a.sf").exists():
                    av.encode(p.clean, tmp / "clean.m4a", "aac")
                    encrypt_file(tmp / "clean.m4a", self.dir / "clean.m4a.sf")
                with SessionLocal() as db:
                    meta = dict(db.get(Recording, self.id).audio or {})
                self._update(audio={**meta, "snr": p.snr_db, "level": p.level_db, "denoised_for_asr": p.blended},
                             peaks=waveform(p.speakers))
        return p.speakers, p.asr, p.clean

    def _speakers(self, audio):
        from engine.speakers import Diarization, Turn
        if self._has("speakers"):
            z = self._load("speakers")
            return Diarization([Turn(float(a), float(b), int(k)) for a, b, k in z["turns"]], z["centroids"],
                               speech=[tuple(map(float, x)) for x in z["speech"]])
        with self.stage("speakers"):
            d = with_model(_diarizer)(audio, self.opts.get("speakers"), progress=self.tick)
            if not d.turns:
                raise DiarizationError("No speech was found in this recording.")
            self._save("speakers", turns=np.array([[t.start, t.end, t.speaker] for t in d.turns]),
                       centroids=d.centroids, speech=np.array(d.speech).reshape(-1, 2))
        return d

    def _words(self, key, audio, diar) -> Transcript:
        if self._has("words"):
            z = json.loads(bytes(self._load("words")["json"]).decode())
            return Transcript(z["language"], z["prob"], [Word(*w) for w in z["words"]])
        with self.stage("words"):
            if not store.installed(key):
                logger.info(f"{key} is not installed yet, downloading it first")
            model = with_model(_asr, key)
            t = transcribe(model, audio, diar.speech, self.opts.get("language", "auto"), self.tick)
            data = json.dumps({"language": t.language, "prob": t.language_prob, "words": [[w.text, w.start, w.end, w.prob] for w in t.words]})
            self._save("words", json=np.frombuffer(data.encode(), np.uint8))
        return t

    def _match(self, centroids) -> list[Match]:
        with SessionLocal() as db:
            rows = db.query(Profile).filter_by(user_id=self.user_id).all()
            profiles = [(p.id, p.name, [open_vector(s.voiceprint) for s in p.samples]) for p in rows]
        return identify(centroids, profiles)

    def _tones(self, audio, segments):
        out = [(None, None)] * len(segments)
        if not self.opts.get("tone", True):
            return out
        with self.stage("tone"):
            model = with_model(_tone)
            for i, s in enumerate(segments):
                clip = audio[int(s.start * SR): int(s.end * SR)]
                if len(clip) >= 0.8 * SR and not s.overlap:
                    label, score, _ = model(clip)
                    if score >= 0.6:                         # below that the model is guessing
                        out[i] = (label, round(score, 3))
                self.tick((i + 1) / len(segments))
        return out

    def _translate(self, key, audio, segments, language):
        if not self.opts.get("translate") or language == "en":
            return [None] * len(segments)
        with self.stage("translate"):
            if key == "whisper-turbo":                       # turbo was never trained to translate
                key = next((k for k in ("whisper-small", "whisper-base") if store.installed(k)), "whisper-small")
            model = with_model(_asr, key)
            out = []
            for i, s in enumerate(segments):
                clip = audio[max(0, int((s.start - 0.1) * SR)): int((s.end + 0.15) * SR)]
                r = model.transcribe_chunk(clip[: 30 * SR], language, "translate") if len(clip) > SR // 3 else None
                out.append(r.text or None if r else None)
                self.tick((i + 1) / len(segments))
        return out

    def _store(self, diar, turns, script, segments, matches, tones, translations) -> None:
        with SessionLocal() as db:
            r = db.get(Recording, self.id)
            if not r:
                raise JobCancelled()
            db.query(Segment).filter_by(recording_id=r.id).delete()
            db.query(Speaker).filter_by(recording_id=r.id).delete()
            spoke = {s.speaker for s in segments}
            rows = {}
            for i, (c, m) in enumerate(zip(diar.centroids, matches)):
                if i not in spoke:                           # coughs and murmurs with no words
                    continue
                rows[i] = Speaker(recording_id=r.id, idx=i, name=m.name if m.state == "matched" else f"Speaker {len(rows) + 1}",
                                  state=m.state, profile_id=m.profile_id, profile_name=m.name, score=m.score, voiceprint=seal_vector(c))
                db.add(rows[i])
            db.flush()
            for s, (tone, score), tr in zip(segments, tones, translations):
                db.add(Segment(recording_id=r.id, speaker_id=rows[s.speaker].id, start=round(s.start, 3), end=round(s.end, 3), text=s.text,
                               words=[[w.text, round(w.start, 3), round(w.end, 3), round(w.prob, 3)] for w in s.words],
                               confidence=round(s.confidence, 4), overlap=s.overlap, tone=tone, tone_score=score, translation=tr))
            r.turns = [t for t in turns if t[2] in spoke]
            r.language, r.language_prob = script.language, round(script.language_prob, 3)
            r.status, r.stage, r.progress, r.finished_at, r.error = "done", "", 1.0, now(), None
            log(db, r.user_id, "Transcribed", r.title)
            db.commit()
        index.refresh(self.id)


class _Timer:
    def __init__(self, job: Job, key: str):
        self.job, self.key = job, key

    def __enter__(self):
        self.t = time.time()

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.job.stages = [s for s in self.job.stages if s["key"] != self.key] + [
                {"key": self.key, "seconds": round(time.time() - self.t, 1)}]
            self.job._update(stages=self.job.stages, progress=round(self.job.base + self.job.weight, 4))


worker = Worker()


def remove_files(rec_id: str) -> None:
    shutil.rmtree(folder(rec_id), ignore_errors=True)
