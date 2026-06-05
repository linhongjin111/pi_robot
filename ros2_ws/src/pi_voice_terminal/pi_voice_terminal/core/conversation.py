from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .text_normalization import to_simplified_chinese_text


@dataclass
class ConversationContext:
    conversation_id: str
    started_at_ms: int
    last_activity_at_ms: int
    turn_count: int = 0
    no_speech_count: int = 0
    closing: bool = False


@dataclass(frozen=True)
class ConversationTurn:
    role: str
    text: str
    session_id: str
    created_at_ms: int


class ConversationMemory:
    def __init__(self) -> None:
        self._turns_by_conversation: dict[str, list[ConversationTurn]] = {}

    def append(
        self,
        *,
        conversation_id: str,
        role: str,
        text: str,
        session_id: str,
        created_at_ms: int,
    ) -> None:
        clean_text = (text or "").strip()
        if not conversation_id or not clean_text:
            return
        if role not in {"user", "assistant"}:
            return
        turns = self._turns_by_conversation.setdefault(conversation_id, [])
        turns.append(
            ConversationTurn(
                role=role,
                text=clean_text,
                session_id=session_id,
                created_at_ms=created_at_ms,
            )
        )

    def recent_messages(self, *, conversation_id: str, max_turns: int) -> list[dict[str, str]]:
        turns = self._turns_by_conversation.get(conversation_id, [])
        if not turns:
            return []
        kept = turns[-max(0, max_turns) * 2 :] if max_turns > 0 else []
        return [{"role": turn.role, "content": turn.text} for turn in kept]

    def clear(self, conversation_id: str) -> None:
        self._turns_by_conversation.pop(conversation_id, None)


def new_conversation_id() -> str:
    return uuid4().hex


def normalize_end_phrases(phrases: tuple[str, ...]) -> tuple[str, ...]:
    normalized: list[str] = []
    seen: set[str] = set()
    for phrase in phrases:
        item = to_simplified_chinese_text(phrase.strip()).lower()
        if not item or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return tuple(normalized)


def is_conversation_end_phrase(
    text: str,
    *,
    phrases: tuple[str, ...],
    max_chars: int = 12,
) -> bool:
    normalized = to_simplified_chinese_text((text or "").strip()).lower()
    if not normalized or len(normalized) > max_chars:
        return False
    return any(phrase in normalized for phrase in normalize_end_phrases(phrases))


def sanitize_context_messages(messages: Any) -> list[dict[str, str]]:
    if not isinstance(messages, list):
        return []
    sanitized: list[dict[str, str]] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        clean_content = content.strip()
        if not clean_content:
            continue
        sanitized.append({"role": role, "content": clean_content})
    return sanitized
