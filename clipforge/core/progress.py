"""Weighted overall progress and a smoothed ETA."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from clipforge.core.config import ProgressConfig


def clamp01(value: float) -> float:
    """Keep a fraction inside 0..1."""
    return max(0.0, min(1.0, float(value)))


def format_eta_range(seconds: float, slack: float) -> str:
    """Human range such as 'a few minutes', not a ticking countdown."""
    mid = max(0.0, float(seconds))
    span = max(0.0, slack)
    low = mid * (1.0 - span)
    high = mid * (1.0 + span)
    return _bucket_range(low, high)


def _bucket_range(low: float, high: float) -> str:
    mid = (low + high) / 2.0
    if high < 45:
        return "less than a minute"
    if high < 90:
        return "about a minute"
    if mid < 180:
        return "a few minutes"
    if mid < 480:
        return "several minutes"
    if mid < 900:
        return "about 10 minutes"
    if mid < 1500:
        return "about 15–20 minutes"
    if mid < 2700:
        return "about half an hour"
    if mid < 5400:
        return "about an hour"
    return "more than an hour"


@dataclass
class ProgressSnapshot:
    """One reading the pipeline copies onto a ProgressEvent."""

    overall: float
    eta_seconds: float | None
    eta_label: str | None
    stage_fractions: dict[str, float] = field(default_factory=dict)
    ui_step: str = ""
    ui_status: dict[str, str] = field(default_factory=dict)


class ProgressTracker:
    """Monotonic weighted progress and an EMA throughput ETA."""

    def __init__(self, config: ProgressConfig, clock=time.monotonic) -> None:
        self.config = config
        self._clock = clock
        self._weights = config.stage_weights.model_dump()
        self._order = list(self._weights)
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        """Start a fresh run. Overall progress never decreases after this."""
        now = self._clock()
        self.started = now
        self.overall = 0.0
        self._stage = {name: 0.0 for name in self._order}
        self._ema_rate: float | None = None
        self._samples = 0
        self._last_time = now
        self._last_overall = 0.0
        self._eta: float | None = None
        self._eta_at = now
        self._eta_overall = 0.0
        self._source_index = 0
        self._source_count = 1

    def set_sources(self, index: int, count: int) -> None:
        """Keep overall progress monotonic across several sources in one job."""
        self._source_index = max(0, index)
        self._source_count = max(1, count)
        if index > 0:
            for name in self._order:
                self._stage[name] = 0.0

    def note(self, stage: str, fraction: float, now: float | None = None) -> ProgressSnapshot:
        """Record a stage fraction and return the weighted snapshot."""
        stamp = self._clock() if now is None else now
        with self._lock:
            if stage in self._stage:
                self._stage[stage] = max(self._stage[stage], clamp01(fraction))
            inner = self._weighted()
            scaled = (self._source_index + inner) / self._source_count
            self.overall = max(self.overall, clamp01(scaled))
            self._observe(stamp)
            return self._tick_unlocked(stamp, stage=stage)

    def tick(self, now: float | None = None, stage: str | None = None) -> ProgressSnapshot:
        """Refresh the ETA while the bar is idle so a stall can still grow slowly."""
        stamp = self._clock() if now is None else now
        with self._lock:
            return self._tick_unlocked(stamp, stage=stage)

    def _tick_unlocked(self, stamp: float, stage: str | None = None) -> ProgressSnapshot:
        eta = self._eta_now(stamp)
        label = None if eta is None else format_eta_range(eta, self.config.eta.range_slack)
        current = stage or self._current_stage()
        return ProgressSnapshot(
            overall=self.overall,
            eta_seconds=eta,
            eta_label=label,
            stage_fractions=dict(self._stage),
            ui_step=self._ui_step(current),
            ui_status=self.ui_status(),
        )

    def ui_status(self) -> dict[str, str]:
        """pending, current, or done for each checklist step."""
        status: dict[str, str] = {}
        current_set = False
        for step in self.config.ui_steps:
            done = all(self._stage.get(name, 0.0) >= 1.0 for name in step.stages)
            started = any(self._stage.get(name, 0.0) > 0.0 for name in step.stages)
            if done:
                status[step.key] = "done"
            elif started and not current_set:
                status[step.key] = "current"
                current_set = True
            else:
                status[step.key] = "pending"
        if not current_set:
            for step in self.config.ui_steps:
                if status.get(step.key) != "done":
                    status[step.key] = "current"
                    break
        return status

    def _weighted(self) -> float:
        total = sum(self._weights.values()) or 1.0
        return sum(self._weights[name] * self._stage.get(name, 0.0) for name in self._order) / total

    def _observe(self, now: float) -> None:
        dt = now - self._last_time
        if dt <= 0:
            self._last_overall = self.overall
            return
        gained = max(0.0, self.overall - self._last_overall)
        instant = gained / dt
        alpha = clamp01(self.config.eta.ema_alpha)
        if self._ema_rate is None:
            self._ema_rate = instant
        else:
            self._ema_rate = alpha * instant + (1.0 - alpha) * self._ema_rate
        self._samples += 1
        self._last_time = now
        self._last_overall = self.overall

    def _eta_now(self, now: float) -> float | None:
        elapsed = now - self.started
        eta_cfg = self.config.eta
        if (
            elapsed < eta_cfg.min_elapsed_s
            or self.overall < eta_cfg.min_progress
            or self._samples < eta_cfg.min_samples
            or self._ema_rate is None
            or self._ema_rate <= 1e-9
            or self.overall >= 1.0
        ):
            return None
        raw = (1.0 - self.overall) / self._ema_rate
        moved = self.overall > self._eta_overall + 1e-9
        if self._eta is None:
            self._eta = raw
            self._eta_at = now
            self._eta_overall = self.overall
            return raw
        dt = max(0.0, now - self._eta_at)
        if moved:
            chosen = min(raw, self._eta)
        else:
            chosen = min(raw, self._eta + dt * eta_cfg.stall_rise)
            chosen = max(chosen, self._eta)
        self._eta = max(0.0, chosen)
        self._eta_at = now
        self._eta_overall = self.overall
        return self._eta

    def _ui_step(self, stage: str) -> str:
        for step in self.config.ui_steps:
            if stage in step.stages:
                return step.key
        return stage

    def _current_stage(self) -> str:
        for name in self._order:
            if self._stage.get(name, 0.0) < 1.0:
                return name
        return self._order[-1] if self._order else ""
