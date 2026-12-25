"""Structured logging: readable lines on the console, JSON lines on disk."""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def _configure() -> logging.Logger:
    root = logging.getLogger("speechforge")
    if root.handlers:
        return root
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    root.propagate = False
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s  %(message)s", "%H:%M:%S"))
    root.addHandler(console)
    try:
        log_dir = Path(os.environ.get("DATA_DIR", "data")) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(log_dir / "speechforge.jsonl", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(JsonFormatter())
        root.addHandler(fh)
    except OSError as exc:
        root.warning(f"File logging is off: {exc}")
    return root


def get_logger(name: str) -> logging.Logger:
    _configure()
    return logging.getLogger(f"speechforge.{name}")
