from __future__ import annotations

_HARD_BOUNDARIES = "。！？；!?;\n"
_SOFT_BOUNDARIES = "，,、 "
_STRUCTURED_PREFIXES = ("{", "```json", "```", "[")
_STRUCTURED_MARKERS = ('"reply_text"', '"actions"', '"arguments"', '"name"')


def looks_like_structured_stream(text: str) -> bool:
    candidate = (text or "").strip()
    if not candidate:
        return False

    lowered = candidate.casefold()
    if any(lowered.startswith(prefix) for prefix in _STRUCTURED_PREFIXES):
        return True
    marker_hits = sum(1 for marker in _STRUCTURED_MARKERS if marker in candidate)
    return marker_hits >= 2


class ReplyTextChunker:
    def __init__(self, *, min_chars: int = 8, max_chars: int = 28) -> None:
        self._min_chars = max(1, min_chars)
        self._max_chars = max(self._min_chars, max_chars)
        self._buffer = ""

    def push(self, delta: str) -> list[str]:
        if not delta:
            return []

        self._buffer += delta
        if looks_like_structured_stream(self._buffer):
            return []

        chunks: list[str] = []
        while True:
            boundary = self._find_hard_boundary()
            if boundary is None and len(self._buffer.strip()) >= self._max_chars:
                boundary = self._find_soft_boundary()
            if boundary is None:
                break

            chunk = self._buffer[:boundary].strip()
            self._buffer = self._buffer[boundary:].lstrip()
            if chunk:
                chunks.append(chunk)
        return chunks

    def flush(self) -> str:
        if looks_like_structured_stream(self._buffer):
            return ""
        chunk = self._buffer.strip()
        self._buffer = ""
        return chunk

    def _find_hard_boundary(self) -> int | None:
        for index, char in enumerate(self._buffer, start=1):
            if char not in _HARD_BOUNDARIES:
                continue
            if len(self._buffer[:index].strip()) < self._min_chars:
                continue
            return index
        return None

    def _find_soft_boundary(self) -> int | None:
        last_boundary = None
        for index, char in enumerate(self._buffer, start=1):
            if char not in _SOFT_BOUNDARIES:
                continue
            if len(self._buffer[:index].strip()) < self._min_chars:
                continue
            last_boundary = index
        return last_boundary
