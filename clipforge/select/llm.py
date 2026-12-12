"""Pluggable moment judge. Invalid JSON falls back to heuristics and never aborts the run."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger
from clipforge.core.models import MomentJudgement
from clipforge.core.paths import repo_root
from clipforge.core.util import sha1_text

_PROMPT_PATH = Path(__file__).with_name("JUDGE_PROMPT.txt")


class LLMClient(Protocol):
    """One completion call. Implementations must not log the API key."""

    def complete(self, system: str, user: str) -> str:
        """Return the raw model text."""


class DisabledClient:
    """Used when the provider is off."""

    def complete(self, system: str, user: str) -> str:
        raise RuntimeError("LLM is off")


def system_prompt() -> str:
    """The judge system prompt shipped with the package."""
    if _PROMPT_PATH.is_file():
        return _PROMPT_PATH.read_text(encoding="utf-8")
    return (repo_root() / "clipforge" / "select" / "JUDGE_PROMPT.txt").read_text(encoding="utf-8")


def make_client(provider: str, config: AppConfig) -> LLMClient | None:
    """Build a client. None means heuristics only."""
    if provider == "off":
        return None
    if provider == "anthropic":
        return _HttpChat(
            url=config.llm.anthropic_url,
            model=config.llm.anthropic_model,
            api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            style="anthropic",
        )
    if provider == "openai":
        return _HttpChat(
            url=config.llm.openai_url,
            model=config.llm.openai_model,
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            style="openai",
        )
    if provider == "ollama":
        return _HttpChat(
            url=os.environ.get("OLLAMA_URL", config.llm.ollama_url),
            model=config.llm.ollama_model,
            api_key="",
            style="ollama",
        )
    log_event(logger(), "llm_unknown_provider", provider=provider)
    return None


def judge_json(
    payload: dict,
    heuristic: MomentJudgement,
    client: LLMClient | None,
    config: AppConfig,
    cache_dir: Path | None = None,
) -> MomentJudgement:
    """Validate the model reply. Retry once. Fall back to heuristic on failure."""
    if client is None:
        return heuristic
    user = json.dumps(payload, ensure_ascii=True)
    system = system_prompt()
    cached = _read_cache(cache_dir, system, user)
    if cached is not None:
        return cached
    attempts = config.llm.max_retries + 1
    last_error = "invalid"
    for attempt in range(attempts):
        try:
            raw = client.complete(system, user if attempt == 0 else user + "\nReturn ONLY valid JSON.")
            data = _extract_json(raw)
            judgement = MomentJudgement.model_validate(data)
            judgement.llm_used = True
            if judgement.virality is not None:
                judgement.virality.confidence = "llm"
            _write_cache(cache_dir, system, user, judgement)
            return judgement
        except (ValidationError, ValueError, RuntimeError, OSError) as exc:
            last_error = type(exc).__name__
            log_event(logger(), "llm_judge_retry", attempt=attempt, error=last_error)
    log_event(logger(), "llm_judge_fallback", error=last_error)
    fallback = heuristic.model_copy(deep=True)
    if fallback.virality is not None:
        fallback.virality.confidence = "llm_fallback"
    return fallback


def _extract_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no json object")
    payload = json.loads(cleaned[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("json was not an object")
    return payload


def _read_cache(cache_dir: Path | None, system: str, user: str) -> MomentJudgement | None:
    if cache_dir is None:
        return None
    path = cache_dir / f"{sha1_text(system, user)}.json"
    if not path.is_file():
        return None
    return MomentJudgement.model_validate_json(path.read_text(encoding="utf-8"))


def _write_cache(cache_dir: Path | None, system: str, user: str, judgement: MomentJudgement) -> None:
    if cache_dir is None:
        return
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{sha1_text(system, user)}.json"
    path.write_text(judgement.model_dump_json(indent=2), encoding="utf-8")


class _HttpChat:
    def __init__(self, url: str, model: str, api_key: str, style: str) -> None:
        self.url = url
        self.model = model
        self.api_key = api_key
        self.style = style

    def complete(self, system: str, user: str) -> str:
        if self.style != "ollama" and not self.api_key:
            raise RuntimeError("missing api key")
        if self.style == "anthropic":
            body = {
                "model": self.model,
                "max_tokens": 1200,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            }
            headers = {
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            }
        elif self.style == "ollama":
            body = {
                "model": self.model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
            headers = {"content-type": "application/json"}
        else:
            body = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
            headers = {"content-type": "application/json", "authorization": f"Bearer {self.api_key}"}
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode(),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
            payload = json.loads(response.read().decode())
        if self.style == "anthropic":
            parts = payload.get("content") or []
            return "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if self.style == "ollama":
            return str((payload.get("message") or {}).get("content") or "")
        choices = payload.get("choices") or []
        if not choices:
            raise RuntimeError("empty completion")
        return str(choices[0].get("message", {}).get("content") or "")
