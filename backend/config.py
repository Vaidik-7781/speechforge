"""Settings, all from environment variables with working defaults."""

import os
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT.parent / "data")).resolve()
MODELS_DIR = Path(os.environ.get("MODELS_DIR", ROOT.parent / "models")).resolve()   # may be read-only
WEB_DIR = Path(os.environ.get("WEB_DIR", ROOT.parent / "frontend" / "dist")).resolve()
DEMO_DIR = ROOT / "assets" / "demo"

DEFAULT_ASR = os.environ.get("WHISPER_MODEL", "small")
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "500"))
MAX_MINUTES = int(os.environ.get("MAX_MINUTES", "180"))
ALLOW_SIGNUP = _bool("ALLOW_SIGNUP", True)
ALLOW_LINKS = _bool("ALLOW_LINKS", True)
ALLOW_PRIVATE_LINKS = _bool("ALLOW_PRIVATE_LINKS", False)
COOKIE_SECURE = _bool("COOKIE_SECURE", False)
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "14"))
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()

os.environ.setdefault("DATA_DIR", str(DATA_DIR))
