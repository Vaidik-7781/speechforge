# 1. Build the web app
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. Python and the speech models. FFmpeg comes with the imageio-ffmpeg wheel, which avoids a large apt install;
#    if that build cannot run on this machine, the system package is used instead.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt
RUN python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())" \
  || (apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*)

FROM base AS models
ARG WHISPER_MODEL=small
ENV MODELS_DIR=/models DATA_DIR=/tmp/data WHISPER_MODEL=${WHISPER_MODEL}
# Only the files the installer needs, so editing the app does not download the models again.
COPY backend/config.py backend/setup_models.py ./
COPY backend/engine/__init__.py backend/engine/registry.py backend/engine/runtime.py backend/engine/whisper_onnx.py ./engine/
COPY backend/utils/ ./utils/
RUN python setup_models.py

# 3. The app
FROM base AS app
ARG WHISPER_MODEL=small
ENV MODELS_DIR=/models DATA_DIR=/data WEB_DIR=/web WHISPER_MODEL=${WHISPER_MODEL} NUMBA_CACHE_DIR=/tmp/numba HOME=/tmp
RUN useradd --system --uid 10001 --no-create-home speechforge && mkdir /data && chown speechforge /data
COPY --from=models /models /models
COPY --from=web /web/dist /web
COPY backend/ ./
USER speechforge
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=6 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
