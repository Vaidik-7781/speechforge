#!/usr/bin/env bash
# SpeechForge — local development startup
# Usage: bash run.sh

set -e

echo "🎙️  SpeechForge — Speech Data Annotation Pipeline"
echo "=================================================="

# Check .env
if [ ! -f .env ]; then
  echo "⚠️  No .env found. Copying from .env.example..."
  cp .env.example .env
  echo "   Edit .env and add your HF_TOKEN before running diarization."
fi

# Load env vars
export $(grep -v '^#' .env | xargs)

# Check FFmpeg
if ! command -v ffmpeg &> /dev/null; then
  echo "❌  FFmpeg not found. Install it first:"
  echo "    macOS:  brew install ffmpeg"
  echo "    Linux:  sudo apt install ffmpeg"
  exit 1
fi
echo "✅  FFmpeg found: $(ffmpeg -version 2>&1 | head -1)"

# Check Python
if ! command -v python3 &> /dev/null; then
  echo "❌  Python 3 not found."
  exit 1
fi

# Check Node
if ! command -v node &> /dev/null; then
  echo "❌  Node.js not found. Install from https://nodejs.org"
  exit 1
fi

# Backend
echo ""
echo "📦  Installing backend dependencies..."
cd backend
pip install -r requirements.txt -q
mkdir -p ../data/logs ../data/jobs

echo "🚀  Starting FastAPI backend on http://localhost:8000..."
uvicorn main:app --reload --port 8000 &
BACKEND_PID=$!
cd ..

# Frontend
echo ""
echo "📦  Installing frontend dependencies..."
cd frontend
npm install --silent

echo "🌐  Starting React frontend on http://localhost:5173..."
npm run dev &
FRONTEND_PID=$!
cd ..

echo ""
echo "=================================================="
echo "✅  SpeechForge running!"
echo "   Frontend : http://localhost:5173"
echo "   API docs : http://localhost:8000/docs"
echo "   Press Ctrl+C to stop both services."
echo "=================================================="

# Wait and cleanup on exit
trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Stopped.'" EXIT
wait
