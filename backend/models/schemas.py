"""
Pydantic schemas for SpeechForge API request/response validation.
"""

from pydantic import BaseModel, field_validator
from typing import Optional


class JobRequest(BaseModel):
    source: str
    language: str = "auto"
    num_speakers: Optional[int] = None

    @field_validator("source")
    @classmethod
    def source_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("source must not be empty")
        return v.strip()

    @field_validator("language")
    @classmethod
    def valid_language(cls, v: str) -> str:
        allowed = {
            "auto","en","hi","ta","te","bn",
            "kn","ml","mr","gu","pa","ur",
        }
        if v not in allowed:
            raise ValueError(f"language must be one of: {', '.join(sorted(allowed))}")
        return v

    @field_validator("num_speakers")
    @classmethod
    def valid_speakers(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and not (1 <= v <= 20):
            raise ValueError("num_speakers must be between 1 and 20")
        return v


class JobResponse(BaseModel):
    job_id: str
    status: str


class AudioMeta(BaseModel):
    original_sr: int
    original_channels: int
    original_format: str
    processed_sr: int
    duration_seconds: float
    rms_db: float
    num_samples: int


class Segment(BaseModel):
    start: float
    end: float
    speaker: str
    text: str
    emotion: str
    emotion_confidence: float
    speaker_coverage: float


class JobDetail(BaseModel):
    job_id: str
    source: str
    language: str
    status: str
    current_stage: Optional[str]
    progress: int
    error: Optional[str]
    completed_stages: list[str]
    created_at: str
    updated_at: str
    audio_meta: Optional[AudioMeta] = None
    num_segments: Optional[int] = None
    num_speakers: Optional[int] = None
    emotion_distribution: Optional[dict] = None
    segments: Optional[list[Segment]] = None
