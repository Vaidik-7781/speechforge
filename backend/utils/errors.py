"""Custom exception hierarchy for SpeechForge pipeline stages."""


class SpeechForgeError(Exception):
    """Base exception for all pipeline errors."""


class AcquisitionError(SpeechForgeError):
    """yt-dlp download or FFmpeg extraction failure."""


class PreprocessingError(SpeechForgeError):
    """Audio normalization or format validation failure."""


class TranscriptionError(SpeechForgeError):
    """Whisper ASR failure."""


class DiarizationError(SpeechForgeError):
    """pyannote speaker diarization failure."""


class EmotionTaggingError(SpeechForgeError):
    """Emotion recognition model failure."""


class ExportError(SpeechForgeError):
    """Output serialization failure."""
