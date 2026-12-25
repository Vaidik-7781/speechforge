from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

import config
from db import Activity, Login, Profile, Recording, User, log
from search import index
from security import (COOKIE, RateLimit, check_password, close_session, current_user, get_db, hash_password, open_session,
                      request_token, verify_login)
from worker import remove_files, worker

router = APIRouter(prefix="/api/auth", tags=["account"])
attempts = RateLimit(limit=8, window=600)


class Credentials(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Enter a valid email address.")
        return v


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)


class Settings(BaseModel):
    model: str | None = Field(None, pattern="^(tiny|base|small|turbo)$")
    language: str | None = Field(None, max_length=8)
    theme: str | None = Field(None, pattern="^(light|dark|system)$")
    tone: bool | None = None
    translate: bool | None = None
    keep_days: int | None = Field(None, ge=0, le=3650)


class Account(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    settings: Settings | None = None


class PasswordChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)


class Confirm(BaseModel):
    password: str = Field(max_length=200)


def public(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email,
            "settings": {"model": config.DEFAULT_ASR, "language": "auto", "theme": "system", "tone": True, "translate": False,
                         "keep_days": 0, **(user.settings or {})}}


def _signed_in(db: Session, user: User, response: Response) -> dict:
    token = open_session(db, user)
    db.commit()
    response.set_cookie(COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=config.COOKIE_SECURE)
    return {"user": public(user), "token": token}


@router.post("/register", status_code=201)
def register(body: Registration, response: Response, db: Session = Depends(get_db)):
    if not config.ALLOW_SIGNUP and db.query(User).count():
        raise HTTPException(403, "New accounts are turned off on this server.")
    if db.query(User).filter_by(email=body.email).first():
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    user = User(name=body.name.strip(), email=body.email, password=hash_password(body.password), settings={})
    db.add(user)
    db.flush()
    log(db, user.id, "Created the account")
    return _signed_in(db, user, response)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else ''}|{body.email}"
    attempts.check(key)
    user = db.query(User).filter_by(email=body.email).first()
    if not verify_login(user, body.password):
        attempts.fail(key)
        raise HTTPException(401, "The email or password is not correct.")
    attempts.reset(key)
    log(db, user.id, "Signed in")
    return _signed_in(db, user, response)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    close_session(db, request_token(request))
    db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return public(user)


@router.patch("/me")
def update_me(body: Account, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.name:
        user.name = body.name.strip()
    if body.settings:
        user.settings = {**(user.settings or {}), **body.settings.model_dump(exclude_none=True)}
    db.commit()
    return public(user)


@router.post("/me/password")
def change_password(body: PasswordChange, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not check_password(body.current, user.password):
        raise HTTPException(400, "The current password is not correct.")
    user.password = hash_password(body.new)
    db.query(Login).filter_by(user_id=user.id).delete()      # signs out every other device
    log(db, user.id, "Changed the password")
    return _signed_in(db, user, response)


@router.get("/me/activity")
def activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Activity).filter_by(user_id=user.id).order_by(Activity.id.desc()).limit(100)
    return [{"action": a.action, "detail": a.detail, "at": a.at.isoformat() + "Z"} for a in rows]


@router.post("/me/delete")
def delete_account(body: Confirm, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not check_password(body.password, user.password):
        raise HTTPException(400, "The password is not correct.")
    ids = [r.id for r in db.query(Recording.id).filter_by(user_id=user.id)]
    for i in ids:
        worker.cancel(i)
    db.query(Recording).filter_by(user_id=user.id).delete()
    db.query(Profile).filter_by(user_id=user.id).delete()
    db.delete(user)
    db.commit()
    for i in ids:
        index.refresh(i)
        remove_files(i)
    response.delete_cookie(COOKIE)
    return {"ok": True}
