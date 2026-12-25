"""Custom exception hierarchy for SpeechForge."""


class SpeechForgeError(Exception):
    """Base exception. The message is safe to show to the user."""


class AcquisitionError(SpeechForgeError):
    """Upload, link download or FFmpeg decoding failure."""


class PreprocessingError(SpeechForgeError):
    """Audio normalization or validation failure."""


class TranscriptionError(SpeechForgeError):
    """Whisper ASR failure."""


class DiarizationError(SpeechForgeError):
    """Speaker diarization failure."""


class ModelError(SpeechForgeError):
    """A model could not be downloaded or loaded."""


class JobCancelled(SpeechForgeError):
    """The recording was deleted or the job was stopped while it was running."""
