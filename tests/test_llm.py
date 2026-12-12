"""The judge falls back when the model returns garbage, and stays off when disabled."""

from __future__ import annotations

from clipforge.core.models import MomentJudgement, PlatformFitScore, Virality
from clipforge.select.llm import judge_json, make_client


class _Garbage:
    def complete(self, system: str, user: str) -> str:
        return "this is not json"


def _heuristic() -> MomentJudgement:
    return MomentJudgement(
        keep=True,
        start=1,
        end=30,
        punchline_ts=10,
        virality=Virality(score=6, reasons=["clear payoff", "audible speech"], biggest_retention_risk="slow hook"),
        platform_fit={"tiktok": PlatformFitScore(score=7, note="ok")},
        hook_title="Watch This Moment",
    )


def test_off_client(app_config) -> None:
    assert make_client("off", app_config) is None
    result = judge_json({}, _heuristic(), None, app_config)
    assert result.llm_used is False


def test_garbage_falls_back(app_config, tmp_path) -> None:
    result = judge_json({"window": 1}, _heuristic(), _Garbage(), app_config, tmp_path)
    assert result.llm_used is False
    assert result.hook_title == "Watch This Moment"
