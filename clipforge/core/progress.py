"""Weighted overall progress and a stage-measured ETA."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field

from clipforge.core.config import ProgressConfig


def clamp01(value: float) -> float:
    """Keep a fraction inside 0..1."""
    return max(0.0, min(1.0, float(value)))


def format_eta_range(seconds: float, slack: float) -> str:
    """Countdown label such as 'about 5 min', or 'finishing up' near the end."""
    del slack
    return format_eta_label(seconds, finishing_below_s=50.0)


def format_eta_label(seconds: float, finishing_below_s: float) -> str:
    """Honest remaining-time text. Small leftovers become 'finishing up'."""
    remaining = max(0.0, float(seconds))
    if remaining < max(0.0, finishing_below_s):
        return "finishing up"
    minutes = max(1, int(math.ceil(remaining / 60.0)))
    return f"about {minutes} min"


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
    """Monotonic weighted progress and an ETA from measured stage time."""

    def __init__(self, config: ProgressConfig, clock=time.monotonic) -> None:
        self.config = config
        self._clock = clock
        self._weights = config.stage_weights.model_dump()
        self._priors = config.stage_prior_s.model_dump()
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
        self._shown_minutes: int | None = None
        self._source_index = 0
        self._source_count = 1
        self._stage_started: dict[str, float] = {}
        self._stage_done_s: dict[str, float] = {}

    def set_sources(self, index: int, count: int) -> None:
        """Keep overall progress monotonic across several sources in one job."""
        self._source_index = max(0, index)
        self._source_count = max(1, count)
        if index > 0:
            for name in self._order:
                self._stage[name] = 0.0
            self._stage_started = {}
            self._stage_done_s = {}

    def note(self, stage: str, fraction: float, now: float | None = None) -> ProgressSnapshot:
        """Record a stage fraction and return the weighted snapshot."""
        stamp = self._clock() if now is None else now
        with self._lock:
            if stage in self._stage:
                self._mark_stage(stage, clamp01(fraction), stamp)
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
        label = None if eta is None else self._label_for(eta)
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

    def _mark_stage(self, stage: str, fraction: float, now: float) -> None:
        previous = self._stage.get(stage, 0.0)
        if fraction > 0.0 and stage not in self._stage_started:
            self._stage_started[stage] = now
        self._stage[stage] = max(previous, fraction)
        if self._stage[stage] >= 1.0 and stage not in self._stage_done_s:
            started = self._stage_started.get(stage, now)
            self._stage_done_s[stage] = max(0.0, now - started)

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
        if elapsed < eta_cfg.min_elapsed_s or self.overall < eta_cfg.min_progress or self._samples < eta_cfg.min_samples:
            return None
        if self.overall >= 1.0:
            return None
        raw = self._remaining(now, elapsed)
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

    def _remaining(self, now: float, elapsed: float) -> float:
        """Sum remaining work from per-stage measurements, blended with overall throughput."""
        stage_left = 0.0
        blend = clamp01(self.config.eta.stage_blend)
        min_frac = clamp01(self.config.eta.stage_min_fraction)
        for name in self._order:
            frac = self._stage.get(name, 0.0)
            if frac >= 1.0:
                continue
            prior = float(self._priors.get(name, 30.0))
            measured = 0.0
            started = self._stage_started.get(name)
            if started is not None:
                measured = max(0.0, now - started)
            prior_left = prior * (1.0 - frac)
            if frac >= min_frac and measured > 0.0:
                stage_rate = frac / measured
                measured_left = (1.0 - frac) / max(stage_rate, 1e-9)
                stage_left += blend * measured_left + (1.0 - blend) * prior_left
            elif measured > 0.0 and prior > 0.0:
                # Still early in the stage: keep the prior, stretched if this stage is already slow.
                stretch = max(1.0, measured / max(prior * max(frac, 0.02), 1e-6))
                stage_left += prior_left * min(stretch, 3.0)
            else:
                stage_left += prior_left
        overall_left = stage_left
        if self._ema_rate is not None and self._ema_rate > 1e-9:
            overall_left = (1.0 - self.overall) / self._ema_rate
        elif elapsed > 0.0 and self.overall > 0.0:
            overall_left = elapsed * (1.0 - self.overall) / self.overall
        # A fast opening stage must not shrink the remaining expensive stages.
        return max(stage_left, 0.45 * stage_left + 0.55 * overall_left)

    def _label_for(self, seconds: float) -> str:
        """Show a minute count that only counts down, then 'finishing up'."""
        eta_cfg = self.config.eta
        still_early = self.overall < eta_cfg.finish_progress or any(
            self._stage.get(name, 0.0) < 1.0 for name in self._order[:-1]
        )
        if seconds < eta_cfg.finishing_below_s or (still_early and seconds < 60.0):
            return "finishing up"
        minutes = max(1, int(math.ceil(seconds / 60.0)))
        if self._shown_minutes is not None:
            minutes = min(minutes, self._shown_minutes)
        self._shown_minutes = minutes
        return f"about {minutes} min"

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
