"""Passwords, sign-in sessions, and encryption of everything that contains a voice."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import struct
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO, Iterator

import numpy as np
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from config import SESSION_DAYS
from crypto import AUDIO as _AES
from db import Login, SessionLocal, User, now

COOKIE = "speechforge_session"


# ── passwords and sessions ───────────────────────────────────────────────


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, _, h = stored.partition("$")
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(got.hex(), h)


_DUMMY = hash_password("not a real password")


def verify_login(user: User | None, password: str) -> bool:
    """Takes the same time whether or not the account exists."""
    ok = check_password(password, user.password if user else _DUMMY)
    return ok and user is not None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.query(Login).filter(Login.expires_at < now()).delete()
    db.add(Login(token_hash=_token_hash(token), user_id=user.id, expires_at=now() + timedelta(days=SESSION_DAYS)))
    return token


def close_session(db: Session, token: str | None) -> None:
    if token:
        db.query(Login).filter_by(token_hash=_token_hash(token)).delete()


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


def request_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get(COOKIE)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request_token(request)
    row = db.get(Login, _token_hash(token)) if token else None
    user = db.get(User, row.user_id) if row and row.expires_at > now() else None
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return user


class RateLimit:
    """Slows password guessing: at most `limit` failures per key in `window` seconds."""

    def __init__(self, limit: int, window: int):
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if t > time.time() - self.window]
            self._hits[key] = hits
            if len(hits) >= self.limit:
                raise HTTPException(429, "Too many failed attempts. Wait a few minutes and try again.")

    def fail(self, key: str) -> None:
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits.clear()
            self._hits.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


# ── voiceprints ──────────────────────────────────────────────────────────


def seal_vector(v: np.ndarray) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + _AES.encrypt(nonce, np.asarray(v, np.float32).tobytes(), b"voiceprint")


def open_vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(_AES.decrypt(blob[:12], blob[12:], b"voiceprint"), np.float32)


# ── audio files ──────────────────────────────────────────────────────────
# Layout: magic, 8-byte file nonce, 8-byte plain size, then AES-256-GCM blocks of 64 KiB.
# Independent blocks let the player seek without decrypting the whole recording.

MAGIC = b"SFA1"
BLOCK = 64 * 1024
TAG = 16
HEADER = len(MAGIC) + 8 + 8


def encrypt_file(src: Path, dst: Path) -> None:
    size = src.stat().st_size
    prefix = secrets.token_bytes(8)
    head = MAGIC + prefix + struct.pack(">Q", size)
    tmp = dst.with_suffix(dst.suffix + ".part")
    with open(src, "rb") as i, open(tmp, "wb") as o:
        o.write(head)
        n = 0
        while block := i.read(BLOCK):
            o.write(_AES.encrypt(prefix + struct.pack(">I", n), block, head))
            n += 1
    os.replace(tmp, dst)


class SealedFile:
    def __init__(self, path: Path):
        self.path = path
        with open(path, "rb") as f:
            self.head = f.read(HEADER)
        if self.head[:4] != MAGIC:
            raise ValueError("Not an encrypted audio file")
        self.prefix = self.head[4:12]
        self.size = struct.unpack(">Q", self.head[12:20])[0]

    def stream(self, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        end = self.size - 1 if end is None else min(end, self.size - 1)
        with open(self.path, "rb") as f:
            for n in range(start // BLOCK, end // BLOCK + 1):
                f.seek(HEADER + n * (BLOCK + TAG))
                plain = _AES.decrypt(self.prefix + struct.pack(">I", n), f.read(BLOCK + TAG), self.head)
                lo = max(0, start - n * BLOCK)
                hi = min(len(plain), end - n * BLOCK + 1)
                yield plain[lo:hi]

    def copy_to(self, out: BinaryIO) -> None:
        for chunk in self.stream() if self.size else ():
            out.write(chunk)
