# 🎙️ SpeechForge — Speech Data Annotation Pipeline

A full-stack pipeline for acquiring, processing, and annotating speech/audio data at scale.
Built to produce clean structured outputs (RTTM, JSON, CSV) for downstream TTS/ASR model training.

## What It Does

Given a YouTube URL or local audio/video file, SpeechForge runs a full annotation pipeline:

1. **Acquisition** — Downloads video via `yt-dlp`, extracts audio with `FFmpeg`
2. **Preprocessing** — Resamples, normalizes, converts to mono WAV via `librosa` / `soundfile`
3. **Transcription** — Runs OpenAI Whisper ASR (multilingual, supports 8+ Indian languages)
4. **Speaker Diarization** — Identifies "who spoke when" using `pyannote.audio`, outputs RTTM
5. **Emotion Tagging** — Classifies each speech segment's emotion (wav2vec2-based model)
6. **Export** — Produces JSON annotations, RTTM files, and CSV summaries for model training

## Tech Stack

| Layer | Tech |
|---|---|
| Audio acquisition | `yt-dlp`, `FFmpeg` |
| Audio processing | `librosa`, `torchaudio`, `soundfile` |
| ASR / Transcription | `openai-whisper` (multilingual) |
| Speaker diarization | `pyannote.audio` |
| Emotion recognition | `transformers` (wav2vec2-based) |
| Backend API | `FastAPI`, `Python 3.10+` |
| Task queue | `asyncio` + job state store (JSON) |
| Frontend | `React`, `Tailwind CSS` |
| Structured outputs | RTTM, JSON, CSV |

## Project Structure

```
speechforge/
├── backend/
│   ├── main.py                  # FastAPI app entry point
│   ├── pipeline/
│   │   ├── acquire.py           # yt-dlp + FFmpeg acquisition
│   │   ├── preprocess.py        # librosa/soundfile audio normalization
│   │   ├── transcribe.py        # Whisper ASR (multilingual)
│   │   ├── diarize.py           # pyannote speaker diarization → RTTM
│   │   ├── emotion.py           # wav2vec2 emotion classification
│   │   └── export.py            # JSON / CSV / RTTM structured output
│   ├── utils/
│   │   ├── logger.py            # Structured logging (JSON lines)
│   │   ├── idempotency.py       # Job dedup + resume logic
│   │   └── errors.py            # Custom exception classes
│   ├── routes/
│   │   ├── jobs.py              # POST /jobs, GET /jobs/{id}
│   │   └── exports.py           # GET /jobs/{id}/export/{format}
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.jsx
│   │   ├── components/
│   │   │   ├── JobSubmit.jsx    # URL input + submit
│   │   │   ├── PipelineStatus.jsx # Live stage progress
│   │   │   ├── DiarizationView.jsx # Speaker timeline visualization
│   │   │   ├── EmotionChart.jsx # Emotion distribution per speaker
│   │   │   └── ExportPanel.jsx  # Download RTTM / JSON / CSV
│   │   └── pages/
│   │       ├── Dashboard.jsx
│   │       └── JobDetail.jsx
│   └── package.json
└── README.md
```

## Running Locally

```bash
# Backend
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev
```

## Pipeline Stages & Outputs

### Stage 1 — Acquisition
- Downloads via `yt-dlp` with retry logic and rate-limit handling
- Extracts audio track using `ffmpeg -vn -ar 16000 -ac 1 -f wav`
- Idempotent: skips re-download if checksum matches

### Stage 2 — Preprocessing
- Resamples to 16kHz mono WAV (required by Whisper + pyannote)
- Normalizes amplitude, removes silence padding
- Logs: sample rate, duration, channels, format

### Stage 3 — Transcription (Whisper)
- Runs `whisper.load_model("medium")` for multilingual support
- Detects language automatically; supports Hindi, Tamil, Telugu, Bengali, etc.
- Output: timestamped word-level JSON

### Stage 4 — Speaker Diarization (pyannote)
- Loads `pyannote/speaker-diarization-3.1`
- Outputs RTTM format: `SPEAKER file 1 <start> <dur> <NA> <NA> <speaker_id> <NA> <NA>`
- Validates diarization coverage vs transcript length

### Stage 5 — Emotion Tagging
- Runs `ehcalabres/wav2vec2-lg-xlsr-en-speech-emotion-recognition`
- Tags each diarized segment: neutral / happy / sad / angry / fearful / surprised
- Outputs per-segment emotion scores

### Stage 6 — Export
- `annotations.json` — full merged transcript + speaker + emotion per segment
- `diarization.rttm` — standard RTTM for model training
- `summary.csv` — tabular: start, end, speaker, text, emotion, confidence

## Idempotency & Reliability

Every pipeline stage writes a `.stage_done` checkpoint. If the pipeline crashes mid-run, re-running the same job resumes from the last completed stage — no redundant downloads or reprocessing.

## Sample Output

```json
{
  "job_id": "a3f9c1",
  "source_url": "https://youtube.com/...",
  "language_detected": "hi",
  "duration_seconds": 142.3,
  "segments": [
    {
      "start": 0.0,
      "end": 3.4,
      "speaker": "SPEAKER_00",
      "text": "नमस्ते, आज हम बात करेंगे...",
      "emotion": "neutral",
      "emotion_confidence": 0.87
    }
  ]
}
```
