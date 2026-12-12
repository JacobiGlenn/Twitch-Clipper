"""Normalize TwitchDownloader JSON or plain text, and try a public GQL fallback."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

from clipforge.core.config import AppConfig
from clipforge.core.logging import log_event, logger
from clipforge.core.models import ChatLog, ChatMessage

_LINE = re.compile(
    r"^(?:\[?(?P<hms>\d{1,2}:\d{2}:\d{2}|\d{1,2}:\d{2})\]?|(?P<sec>\d+(?:\.\d+)?))\s+(?P<user>[^\s:]+):\s?(?P<text>.*)$"
)


def load_chat(path: Path, offset_s: float = 0) -> ChatLog:
    """Read JSON or plain text and return normalized messages."""
    text = path.read_text(encoding="utf-8", errors="replace")
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        payload = json.loads(text)
        messages = _from_json(payload)
        source = "json"
    else:
        messages = _from_text(text)
        source = "text"
    shifted = [msg.model_copy(update={"t": msg.t + offset_s}) for msg in messages]
    shifted.sort(key=lambda msg: msg.t)
    return ChatLog(messages=shifted, offset_s=offset_s, source=source)


def _from_json(payload: object) -> list[ChatMessage]:
    if isinstance(payload, dict) and "messages" in payload and "comments" not in payload:
        return [ChatMessage.model_validate(item) for item in payload["messages"]]
    comments = []
    if isinstance(payload, dict):
        comments = payload.get("comments") or []
    elif isinstance(payload, list):
        comments = payload
    messages: list[ChatMessage] = []
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        offset = float(comment.get("content_offset_seconds") or comment.get("t") or 0)
        commenter = comment.get("commenter") or {}
        user = str(commenter.get("display_name") or commenter.get("name") or comment.get("user") or "chat")
        message = comment.get("message") or {}
        if isinstance(message, str):
            body = message
            emotes: list[str] = []
            badges: list[str] = []
        else:
            body = str(message.get("body") or comment.get("text") or "")
            emotes = _emote_names(message, body)
            badges = [str(badge.get("_id") or badge.get("id") or "") for badge in message.get("user_badges") or []]
            badges = [badge for badge in badges if badge]
        messages.append(ChatMessage(t=offset, user=user, text=body, emotes=emotes, badges=badges))
    return messages


def _emote_names(message: dict, body: str) -> list[str]:
    names: list[str] = []
    for emote in message.get("emoticons") or message.get("emotes") or []:
        if isinstance(emote, dict) and emote.get("begin") is not None and emote.get("end") is not None:
            begin = int(emote["begin"])
            end = int(emote["end"]) + 1
            names.append(body[begin:end])
        elif isinstance(emote, str):
            names.append(emote)
    for fragment in message.get("fragments") or []:
        emote = fragment.get("emote")
        if emote and fragment.get("text"):
            names.append(str(fragment["text"]))
    return [name for name in names if name]


def _from_text(text: str) -> list[ChatMessage]:
    messages: list[ChatMessage] = []
    for line in text.splitlines():
        match = _LINE.match(line.strip())
        if not match:
            continue
        if match.group("sec"):
            t = float(match.group("sec"))
        else:
            t = _hms(match.group("hms"))
        messages.append(ChatMessage(t=t, user=match.group("user"), text=match.group("text").strip()))
    return messages


def _hms(value: str) -> float:
    parts = [float(piece) for piece in value.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def download_chat_gql(vod_id: str, dest: Path, config: AppConfig) -> ChatLog | None:
    """Best-effort public chat via Twitch GQL. Failure returns None and the run continues."""
    messages: list[ChatMessage] = []
    offset = 0.0
    try:
        for _ in range(400):
            batch = _gql_page(vod_id, offset, config)
            if not batch:
                break
            messages.extend(batch)
            last = batch[-1].t
            if last <= offset:
                break
            offset = last + 0.01
            if len(batch) < 30:
                break
    except Exception:
        log_event(logger(), "chat_gql_failed", vod_id=vod_id)
        if not messages:
            return None
    if not messages:
        log_event(logger(), "chat_unavailable", vod_id=vod_id)
        return None
    log = ChatLog(messages=messages, source="gql")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(log.model_dump_json(indent=2), encoding="utf-8")
    return log


def _gql_page(vod_id: str, offset: float, config: AppConfig) -> list[ChatMessage]:
    body = json.dumps(
        {
            "operationName": "VideoCommentsByOffsetOrCursor",
            "variables": {"videoID": vod_id, "contentOffsetSeconds": int(offset)},
            "extensions": {
                "persistedQuery": {"version": 1, "sha256Hash": config.twitch.gql_comments_hash}
            },
        }
    ).encode()
    request = urllib.request.Request(
        config.twitch.gql_url,
        data=body,
        headers={"Client-Id": config.twitch.gql_client_id, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        payload = json.loads(response.read().decode())
    comments = (
        payload.get("data", {})
        .get("video", {})
        .get("comments", {})
        .get("edges", [])
    )
    messages: list[ChatMessage] = []
    for edge in comments:
        node = edge.get("node") or {}
        offset_s = float(node.get("contentOffsetSeconds") or 0)
        user = str((node.get("commenter") or {}).get("displayName") or "chat")
        fragments = (node.get("message") or {}).get("fragments") or []
        text = "".join(str(fragment.get("text") or "") for fragment in fragments)
        emotes = [str(fragment.get("text")) for fragment in fragments if fragment.get("emote") and fragment.get("text")]
        if text:
            messages.append(ChatMessage(t=offset_s, user=user, text=text, emotes=emotes))
    return messages
