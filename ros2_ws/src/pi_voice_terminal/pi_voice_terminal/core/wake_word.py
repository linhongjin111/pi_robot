from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WakeWordMatch:
    detected: bool
    command_text: str
    needs_followup_audio: bool


def strip_wake_phrase(text: str, wake_phrase: str) -> str:
    normalized_text = (text or "").strip()
    normalized_phrase = wake_phrase.strip()
    if not normalized_phrase:
        return normalized_text

    for punctuation in ("，", ",", "。", ".", "！", "!", "？", "?", "：", ":", "、", " "):
        prefix = normalized_phrase + punctuation
        if normalized_text.startswith(prefix):
            return normalized_text[len(prefix) :].strip()

    if normalized_text.startswith(normalized_phrase):
        return normalized_text[len(normalized_phrase) :].strip()

    return ""


def classify_wake_text(text: str, wake_phrase: str, *, min_command_chars: int) -> WakeWordMatch:
    stripped = strip_wake_phrase(text, wake_phrase)
    if not stripped:
        normalized_text = (text or "").strip()
        normalized_phrase = wake_phrase.strip()
        detected = bool(normalized_phrase) and normalized_text.startswith(normalized_phrase)
        return WakeWordMatch(
            detected=detected,
            command_text="",
            needs_followup_audio=detected,
        )

    return WakeWordMatch(
        detected=True,
        command_text=stripped,
        needs_followup_audio=len(stripped) < min_command_chars,
    )
