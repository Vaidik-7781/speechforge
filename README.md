# SpeechForge

Turn a recording into a transcript that shows **who** spoke, **what** they said and **when**. It runs entirely on your own computer: no GPU, no API key, no Hugging Face token, no cloud.

![A finished recording: one lane per speaker, the transcript, and the key points](docs/recording.png)

## Start it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose), about 8 GB of memory and 8 GB of free disk space.

```bash
docker compose up --build
```

| Open | What it is |
|---|---|
| http://localhost:8000 | The web app |
| http://localhost:8501 | The same thing in Streamlit |
| http://localhost:8000/api/docs | API documentation |

The first build downloads about 800 MB of speech models and takes a few minutes, depending on your connection. After that it starts in seconds and works offline.

Create an account (it exists only on your computer) and click **Try the sample meeting**. It is a 90-second meeting with three computer-made voices, two of them registered, so you can see matching, an unknown guest, action items and the accuracy test straight away.

Stop with `Ctrl+C` or `docker compose down`. Your data stays in a Docker volume; `docker compose down -v` erases it.

<details>
<summary><b>Without Docker</b></summary>

Needs Python 3.12 or newer and Node.js 20.19 or newer.

```bash
python run.py
```

It sets up everything on the first run and opens the browser. For the Streamlit version, in a second terminal:

```bash
cd streamlit_app
pip install -r requirements.txt
streamlit run app.py
```
</details>

## What it does

| From the project abstract | In the app |
|---|---|
| Upload audio in supported formats | Upload audio or video (up to 3 hours), record with the microphone, or import from a link |
| Preprocessing: noise reduction, normalisation | GTCRN neural noise reduction, high-pass filter, loudness levelling with librosa |
| Speech recognition with Whisper | Whisper tiny, base, small or large-v3-turbo; 31 languages in the menu, including 15 South Asian ones; optional English translation |
| Speaker diarization with pyannote | pyannote segmentation 3.0 with voiceprint clustering; handles overlapping speech and finds the number of speakers |
| Timestamps for sentences or words | Every word has a time. Click a word to hear it; words light up as they are spoken |
| Match registered voices, with consent | Register a voice from the microphone, a file or a finished recording. Consent is required and its date is kept |
| Generic label for unknown speakers | Speaker 1, 2, 3. An uncertain match is only suggested, and you confirm or reject it |
| Easy interface with speaker-wise transcript | One lane per speaker, search, correction tools, light and dark mode, phone layout, plus a Streamlit version |
| Accuracy evaluation | Word error rate and diarization error rate, measured inside the app with a word-by-word comparison |
| Secure processing, controlled access | Accounts; audio, voiceprints and transcripts encrypted with AES-256; automatic deletion; activity log |
| Obtain speaker consent | A recording is only processed after someone confirms that everyone in it agreed. The date is kept |
| Voice matching is not proof of identity | Stated wherever a match is shown and in every Word, text and JSON export |

Also included: summary, action items with due dates, decisions, questions with their answers, topics, chapters, talk-time statistics, tone of voice, search across all recordings, "hear only this person", skip silence, stars and notes, and export to Word, text, SRT, VTT, CSV, JSON and RTTM.

## How accurate is it

Measured with the app itself on 2 processor cores. Lower is better.

| Test | Model | Word errors | Speaker errors |
|---|---|---|---|
| Sample meeting, 3 speakers, clean | small | 0.0% | 0.0% |
| Sample meeting, clean | base | 0.8% | 0.0% |
| Sample meeting with heavy noise (5 dB) | turbo | 5.5% | 0.0% |
| Sample meeting with heavy noise (5 dB) | small | 6.6% | 0.0% |
| Sample meeting with heavy noise (5 dB) | base | 17.9% | 0.0% |
| Hindi, 2 speakers | turbo | 14.9% | not scored |
| Hindi, 2 speakers | small | 27.7% | not scored |
| Real phone call from pyannote.audio (30 s) | small | no reference | 0.0% (5.5% with no tolerance at boundaries) |

Read these with care. The sample meeting and the Hindi clip use computer-made voices, which are easier to understand than real rooms with echo and people far from the microphone, and the clustering thresholds were tuned on a handful of recordings that include the ones above. Expect higher error rates on your own audio. **Accuracy** in the app lets you measure exactly that.

For Hindi and other Indian languages, choose **Large v3 turbo**.

Speed on 2 cores: the 91-second sample takes about 70 seconds with small and 55 with base. Ten minutes of audio with 11 speakers took 4 min 22 s with base. More cores are faster.

## How it works

```
upload / mic / link
   │
   ├─ 1 acquire     FFmpeg decodes anything to 16 kHz mono. Nothing is trimmed, so times stay true
   ├─ 2 clean       levelling and noise reduction
   ├─ 3 speakers    pyannote segmentation → WeSpeaker voiceprints → clustering → who, when
   ├─ 4 words       Whisper on windows cut at pauses → word times from cross-attention
   │                speech that came back empty is transcribed again
   ├─ 5 align       each word goes to a speaker, strays at a speaker change are pulled to their sentence
   ├─ 6 match       voiceprints against registered voices, one person per speaker
   ├─ 7 tone        SenseVoice estimates the tone of each sentence
   └─ 8 translate   optional, Whisper to English
        │
        └─ SQLite with full-text search → key points, statistics and exports, always from your corrections
```

Three decisions worth knowing for a viva:

- **Noise reduction is not applied to everything.** Denoised audio makes voices sound alike: feeding it to the diarizer raised speaker errors from 0% to 28% in a test. So the diarizer always hears the original. Whisper gets a blend, and only when the recording is noisy. Listeners can switch to the clean version.
- **The models run on ONNX Runtime instead of PyTorch.** They are the same Whisper and pyannote networks, but without a gated download, and the install is far smaller. The word-timing code is in `backend/engine/whisper_onnx.py`, the diarizer in `backend/engine/speakers.py`.
- **The summary is extractive.** It picks real sentences and never writes new ones, so it cannot invent something nobody said.

```
backend/
  engine/      model runtimes: Whisper, diarizer, noise reduction, tone, model installer
  pipeline/    the stages above, plus insights, metrics and exports
  routes/      accounts, recordings, voices, search, system
  crypto.py    encryption of everything people said, wrote or were called
  search.py    full-text search index, kept in memory only
  worker.py    background queue; interrupted jobs resume from the last finished stage
  tests/
frontend/      React, Tailwind CSS, Vite
streamlit_app/ Streamlit client for the same API: transcribe, correct, measure accuracy, export
Dockerfile, docker-compose.yml, run.py
```

![People: talk time and voice matches, in dark mode](docs/people-dark.png)

## Settings

Everything has a default. To change ports, the built-in model, upload limits or network access, copy `.env.example` to `.env` and edit it.

By default the app only answers on your own computer. If you open it to a network with `BIND=0.0.0.0`, put it behind HTTPS (browsers only allow the microphone on localhost or HTTPS), set `COOKIE_SECURE=true`, and set `ALLOW_SIGNUP=false` once the accounts exist.

## Privacy

- Uploads are encrypted with AES-256-GCM as soon as they are decoded, and the original file is removed. Voice samples are never stored, only their voiceprints.
- Transcripts, translations, notes, titles, file names, links and the names of speakers are encrypted in the database. Account names and emails, dates, lengths and word counts are not.
- Search needs readable text, so its index exists only in memory while SpeechForge runs. It is rebuilt at every start and never written to disk.
- No recording is processed until someone confirms that everyone in it agreed.
- The encryption key is created in the data volume, next to the data. That protects a copied database file, but not against someone who can copy the whole volume. Set `SECRET_KEY` to keep the key somewhere else. If it is lost, the recordings and transcripts cannot be opened, and SpeechForge refuses to start with a different one.
- Get permission from everyone you record, and from everyone whose voice you register.

## Tests

```bash
cd backend
pip install -r requirements.txt pytest httpx
python setup_models.py
pytest                    # everything, a few minutes
pytest -m "not models"    # without the speech models, a few seconds
```

## If something goes wrong

| Problem | What to do |
|---|---|
| Port already in use | Set `PORT=8080` (or `STREAMLIT_PORT`) in `.env` |
| Processing stops or the container restarts | Give Docker Desktop more memory (Settings, Resources), or choose the base model |
| Two people joined into one, or one split in two | Process again with the number of speakers set, or use "Same person as" in People |
| A YouTube link fails | YouTube changes often. Rebuild with `docker compose build --no-cache` for the newest yt-dlp, or upload the file |
| The microphone does not work | Use http://localhost, not the computer's IP address |

## Models and licences

Whisper (OpenAI, MIT), pyannote segmentation 3.0 (MIT), WeSpeaker ResNet34-LM (CC BY 4.0, trained on VoxCeleb), GTCRN (MIT), SenseVoice small (FunASR model licence). ONNX exports are from the [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) project and are verified by checksum when installed.
