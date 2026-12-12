"""Structured logging with redaction for secrets and sensitive terms."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

_SECRET_PATTERNS = (
    re.compile(r"(?i)(client_secret|api_key|authorization|oauth|bearer)\s*[:=]\s*\S+"),
    re.compile(r"(?i)(sk-[a-z0-9]{10,})"),
)


class RedactFilter(logging.Filter):
    """Drop secret-looking substrings and configured sensitive terms from records."""

    def __init__(self, terms: list[str] | None = None) -> None:
        super().__init__()
        self._terms = [t for t in (terms or []) if len(t) >= 4]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        message = _SECRET_PATTERNS[0].sub(r"\1=[redacted]", message)
        message = _SECRET_PATTERNS[1].sub("[redacted]", message)
        for term in self._terms:
            message = re.sub(re.escape(term), "[redacted]", message, flags=re.IGNORECASE)
        record.msg = message
        record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload["fields"] = fields
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(log_path: Path | None = None, terms: list[str] | None = None) -> logging.Logger:
    """Attach a stderr handler and, when asked, a file handler. Returns the clipforge logger."""
    logger = logging.getLogger("clipforge")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.filters.clear()
    logger.propagate = False
    redact = RedactFilter(terms)
    logger.addFilter(redact)
    stream = logging.StreamHandler()
    stream.setFormatter(JsonFormatter())
    logger.addHandler(stream)
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handle = logging.FileHandler(log_path, encoding="utf-8")
        handle.setFormatter(JsonFormatter())
        logger.addHandler(handle)
    return logger


def log_event(logger: logging.Logger, message: str, **fields: object) -> None:
    """Log one structured event. Do not pass raw sensitive terms or secrets."""
    logger.info(message, extra={"fields": fields})


def logger() -> logging.Logger:
    """Return the process logger, configuring a default stderr handler if needed."""
    log = logging.getLogger("clipforge")
    if not log.handlers:
        configure_logging()
    return log
