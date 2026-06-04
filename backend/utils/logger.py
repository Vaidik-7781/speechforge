"""
Structured JSON Logger
Outputs machine-readable JSON log lines to file + human-readable to console.
"""

import logging
import json
import sys
from pathlib import Path
from datetime import datetime, timezone

Path("data/logs").mkdir(parents=True, exist_ok=True)

LOG_FILE = "data/logs/speechforge.jsonl"


class JsonLineHandler(logging.Handler):
    """Writes one JSON object per log line to a .jsonl file."""

    def __init__(self, filepath: str):
        super().__init__()
        self.filepath = filepath

    def emit(self, record: logging.LogRecord):
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        with open(self.filepath, "a") as f:
            f.write(json.dumps(entry) + "\n")


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.DEBUG)

        # Console handler — human readable
        console = logging.StreamHandler(sys.stdout)
        console.setLevel(logging.INFO)
        console.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s — %(message)s",
            datefmt="%H:%M:%S"
        ))
        logger.addHandler(console)

        # JSON lines file handler
        file_handler = JsonLineHandler(LOG_FILE)
        file_handler.setLevel(logging.DEBUG)
        logger.addHandler(file_handler)

    return logger
