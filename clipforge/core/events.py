"""Typed progress events emitted by Pipeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProgressEvent(BaseModel):
    """One progress update. fraction is 0 to 1 within the current stage."""

    job_id: str
    stage: str
    message: str
    fraction: float = Field(ge=0, le=1)
    overall: float | None = Field(default=None, ge=0, le=1)
    eta_seconds: float | None = None
    eta_label: str | None = None
    level: Literal["info", "warning", "error"] = "info"
    payload: dict[str, Any] = Field(default_factory=dict)
    kind: str = "progress"


EventSink = Callable[[ProgressEvent], None]


class EventBus:
    """Fan-out helper so the CLI and GUI can both listen."""

    def __init__(self, sink: EventSink | None = None) -> None:
        self._sinks: list[EventSink] = [sink] if sink else []

    def subscribe(self, sink: EventSink) -> None:
        """Add a listener."""
        self._sinks.append(sink)

    def emit(self, event: ProgressEvent) -> None:
        """Send one event to every listener."""
        for sink in self._sinks:
            sink(event)
