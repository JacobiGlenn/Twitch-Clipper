"""User-facing errors. The GUI shows user_message and logs the traceback."""


class ClipForgeError(Exception):
    """Base error with a message safe to show in the GUI."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.user_message = message


class ConfigError(ClipForgeError):
    """Config files are missing or invalid."""


class VodUnavailableError(ClipForgeError):
    """The VOD is private, subscriber-only, deleted, or expired."""


class DiskSpaceError(ClipForgeError):
    """Not enough free space to start."""


class MissingToolError(ClipForgeError):
    """A required external tool such as ffmpeg is missing."""


class ValidationFailed(ClipForgeError):
    """An output file failed the ffprobe checks."""


class TranscriptRequired(ClipForgeError):
    """Captions need a transcript file or the optional whisper extra."""
