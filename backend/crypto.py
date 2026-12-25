"""Encryption keys, and sealing of text before it reaches the database."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import LargeBinary
from sqlalchemy.types import TypeDecorator

from config import DATA_DIR, SECRET_KEY


def _master_key() -> bytes:
    if SECRET_KEY:
        return hashlib.sha256(SECRET_KEY.encode()).digest()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret.key"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64encode(secrets.token_bytes(32)))
    return base64.b64decode(path.read_bytes())


_KEY = _master_key()
AUDIO = AESGCM(hashlib.sha256(b"speechforge/audio" + _KEY).digest())
_TEXT = AESGCM(hashlib.sha256(b"speechforge/text" + _KEY).digest())


def seal_text(text: str, field: str) -> bytes:
    """AES-256-GCM. The field name is authenticated too, so a value cannot be moved to another column."""
    nonce = secrets.token_bytes(12)
    return nonce + _TEXT.encrypt(nonce, text.encode(), field.encode())


def open_text(blob: bytes, field: str) -> str:
    try:
        return _TEXT.decrypt(blob[:12], blob[12:], field.encode()).decode()
    except InvalidTag as exc:
        raise ValueError(f"{field} could not be decrypted. The key is different, or the data was changed.") from exc


class SealedText(TypeDecorator):
    """A text column that is encrypted on the way in and decrypted on the way out."""

    impl = LargeBinary
    cache_ok = True

    def __init__(self, field: str):
        super().__init__()
        self.field = field

    def process_bind_param(self, value, dialect):
        return None if value is None else seal_text(value, self.field)

    def process_result_value(self, value, dialect):
        return None if value is None else open_text(value, self.field)


class SealedJSON(SealedText):
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else seal_text(json.dumps(value, ensure_ascii=False), self.field)

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(open_text(value, self.field))
