#!/usr/bin/env python3
"""
Run SpeechForge without Docker, on Windows, macOS or Linux:   python run.py

Creates a virtual environment, installs the packages, downloads the models and builds the web app
(each only the first time), then starts the server. Needs Python 3.12 or newer and Node.js 20 or newer.
"""

import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PORT = os.environ.get("PORT", "8000")


def run(*cmd, cwd=ROOT, env=None):
    print("\n>", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, check=True)


def newest(folder: Path) -> float:
    return max((f.stat().st_mtime for f in folder.rglob("*") if f.is_file()), default=0)


def main():
    if sys.version_info < (3, 12):
        sys.exit("SpeechForge needs Python 3.12 or newer. Get it from https://www.python.org/downloads/")
    req = ROOT / "backend/requirements.txt"
    stamp = VENV / ".installed"
    if not stamp.exists() or stamp.read_text() != req.read_text():
        if not PY.exists():
            run(sys.executable, "-m", "venv", VENV)
        run(PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", req)
        stamp.write_text(req.read_text())

    web, dist = ROOT / "frontend", ROOT / "frontend/dist/index.html"
    if not dist.exists() or newest(web / "src") > dist.stat().st_mtime:
        npm = shutil.which("npm")
        if not npm:
            sys.exit("Node.js is needed to build the web app. Get it from https://nodejs.org")
        run(npm, "ci", "--no-audit", "--no-fund", cwd=web)
        run(npm, "run", "build", cwd=web)

    env = {**os.environ, "DATA_DIR": str(ROOT / "data"), "MODELS_DIR": str(ROOT / "models")}
    run(PY, "setup_models.py", cwd=ROOT / "backend", env=env)

    def open_browser():
        for _ in range(120):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=2)
                print(f"\nSpeechForge is running at http://localhost:{PORT}   (Ctrl+C to stop)\n", flush=True)
                if not os.environ.get("NO_BROWSER"):
                    webbrowser.open(f"http://localhost:{PORT}")
                return
            except OSError:
                time.sleep(1)
    threading.Thread(target=open_browser, daemon=True).start()
    try:
        run(PY, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", PORT, "--no-access-log", cwd=ROOT / "backend", env=env)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
