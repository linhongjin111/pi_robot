from __future__ import annotations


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
