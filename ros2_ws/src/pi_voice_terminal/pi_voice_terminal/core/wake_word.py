from __future__ import annotations

from dataclasses import dataclass
import re

_WAKE_PUNCTUATION = ("，", ",", "。", ".", "！", "!", "？", "?", "：", ":", "、", " ")
_WAKE_CONNECTOR_PREFIXES = (
    "你好",
    "您好",
    "哈喽",
    "hello",
    "hi",
    "啊",
    "呀",
    "呢",
    "哦",
    "喔",
)
_NON_SPEECH_PATTERN = re.compile(r"^[\\(\\[（【].*[\\)\\]）】]$")
_NON_SPEECH_KEYWORDS = (
    "字幕",
    "拍摄",
    "拍攝",
    "caption",
    "music",
    "j chong",
)


@dataclass(frozen=True)
class WakeWordMatch:
    detected: bool
    command_text: str
    needs_followup_audio: bool
    matched_phrase: str = ""
    match_mode: str = "miss"


def _normalize_wake_text(text: str) -> str:
    return "".join(
        character.casefold()
        for character in (text or "").strip()
        if not character.isspace() and character not in _WAKE_PUNCTUATION
    )


def looks_like_non_speech_text(text: str) -> bool:
    candidate = (text or "").strip()
    if not candidate:
        return True

    lowered = candidate.casefold()
    if _NON_SPEECH_PATTERN.match(candidate):
        return True
    if any(keyword in lowered for keyword in _NON_SPEECH_KEYWORDS):
        return True
    return False


def _strip_leading_connectors(text: str) -> str:
    remaining = (text or "").strip()
    while remaining:
        changed = False
        while remaining and (remaining[0].isspace() or remaining[0] in _WAKE_PUNCTUATION):
            remaining = remaining[1:].strip()
            changed = True

        lowered = remaining.casefold()
        for prefix in _WAKE_CONNECTOR_PREFIXES:
            normalized_prefix = prefix.casefold()
            if lowered.startswith(normalized_prefix):
                remaining = remaining[len(prefix) :].strip()
                changed = True
                break

        if not changed:
            break
    return remaining


def _iter_wake_phrases(wake_phrase: str, aliases: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    ordered: list[str] = []
    seen: set[str] = set()
    for candidate in (wake_phrase, *aliases):
        normalized = (candidate or "").strip()
        if not normalized or normalized in seen:
            continue
        if candidate != wake_phrase and len(_normalize_wake_text(normalized)) < 3:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    ordered.sort(key=lambda item: len(_normalize_wake_text(item)), reverse=True)
    return tuple(ordered)


def _strip_exact_prefix(text: str, phrase: str) -> str | None:
    normalized_text = (text or "").strip()
    normalized_phrase = (phrase or "").strip()
    if not normalized_phrase:
        return None

    for punctuation in _WAKE_PUNCTUATION:
        prefix = normalized_phrase + punctuation
        if normalized_text.startswith(prefix):
            return normalized_text[len(prefix) :].strip()

    if normalized_text == normalized_phrase:
        return ""

    if normalized_text.startswith(normalized_phrase):
        return normalized_text[len(normalized_phrase) :].strip()

    return None


def _bounded_edit_distance(left: str, right: str, max_distance: int) -> int | None:
    if max_distance < 0:
        return None
    if abs(len(left) - len(right)) > max_distance:
        return None

    previous = list(range(len(right) + 1))
    for left_index, left_char in enumerate(left, start=1):
        current = [left_index]
        row_min = current[0]
        for right_index, right_char in enumerate(right, start=1):
            substitution_cost = 0 if left_char == right_char else 1
            current_cost = min(
                previous[right_index] + 1,
                current[right_index - 1] + 1,
                previous[right_index - 1] + substitution_cost,
            )
            current.append(current_cost)
            row_min = min(row_min, current_cost)
        if row_min > max_distance:
            return None
        previous = current

    distance = previous[-1]
    if distance > max_distance:
        return None
    return distance


def strip_wake_phrase(
    text: str,
    wake_phrase: str,
    *,
    aliases: tuple[str, ...] | list[str] = (),
    max_edit_distance: int = 0,
) -> str:
    match = classify_wake_text(
        text,
        wake_phrase,
        min_command_chars=1,
        aliases=aliases,
        max_edit_distance=max_edit_distance,
    )
    return match.command_text


def classify_wake_text(
    text: str,
    wake_phrase: str,
    *,
    min_command_chars: int,
    aliases: tuple[str, ...] | list[str] = (),
    max_edit_distance: int = 0,
) -> WakeWordMatch:
    raw_text = (text or "").strip()
    candidates = _iter_wake_phrases(wake_phrase, aliases)

    for candidate in candidates:
        stripped = _strip_exact_prefix(raw_text, candidate)
        if stripped is None:
            continue
        normalized_command = _strip_leading_connectors(stripped)
        return WakeWordMatch(
            detected=True,
            command_text=normalized_command,
            needs_followup_audio=len(normalized_command) < min_command_chars,
            matched_phrase=candidate,
            match_mode="exact" if candidate == wake_phrase.strip() else "alias",
        )

    if max_edit_distance > 0:
        normalized_text = _normalize_wake_text(raw_text)
        for candidate in candidates:
            normalized_candidate = _normalize_wake_text(candidate)
            if (
                not normalized_candidate
                or len(normalized_candidate) < 3
                or len(normalized_text) < len(normalized_candidate)
            ):
                continue
            prefix = normalized_text[: len(normalized_candidate)]
            distance = _bounded_edit_distance(prefix, normalized_candidate, max_edit_distance)
            if distance is None:
                continue
            normalized_command = _strip_leading_connectors(
                normalized_text[len(normalized_candidate) :]
            )
            return WakeWordMatch(
                detected=True,
                command_text=normalized_command,
                needs_followup_audio=len(normalized_command) < min_command_chars,
                matched_phrase=candidate,
                match_mode="fuzzy",
            )

    return WakeWordMatch(
        detected=False,
        command_text="",
        needs_followup_audio=False,
    )
