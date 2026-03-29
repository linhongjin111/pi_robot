from __future__ import annotations

from dataclasses import dataclass

from .clients import WhisperHttpClient, WhisperStreamEvent
from .text_normalization import to_simplified_chinese_text


@dataclass(frozen=True)
class StreamingAsrResult:
    text: str
    language: str | None
    partial_text: str
    error: str | None
    finalized: bool


class StreamingAsrSession:
    def __init__(
        self,
        *,
        whisper: WhisperHttpClient,
        language: str | None,
        sample_rate_hz: int,
        channels: int,
        require_streaming: bool,
    ) -> None:
        self._whisper = whisper
        self._language = language
        self._sample_rate_hz = sample_rate_hz
        self._channels = channels
        self._require_streaming = require_streaming
        self._stream_context = None
        self._stream_session = None
        self._partial_text = ""
        self._final_text = ""
        self._result_language = None if language == "auto" else language
        self._error: str | None = None

    def open(self) -> None:
        try:
            self._stream_context = self._whisper.stream_transcribe(
                language=self._language,
                sample_rate_hz=self._sample_rate_hz,
                channels=self._channels,
            )
            self._stream_session = self._stream_context.__enter__()
        except Exception as exc:
            self._error = str(exc)
            if self._require_streaming:
                raise

    def close(self) -> None:
        if self._stream_context is not None:
            self._stream_context.__exit__(None, None, None)
            self._stream_context = None
            self._stream_session = None

    def send_audio(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes or self._stream_session is None or self._error is not None:
            return
        self._stream_session.send_audio(pcm_bytes)

    def poll(self, *, timeout_s: float = 0.0) -> StreamingAsrResult:
        if self._stream_session is not None and self._error is None:
            try:
                self._consume_events(self._stream_session.drain_events(timeout_s=timeout_s))
            except Exception as exc:
                self._error = str(exc)
                if self._require_streaming:
                    raise
        return StreamingAsrResult(
            text=self._final_text.strip() or self._partial_text.strip(),
            language=self._result_language,
            partial_text=self._partial_text.strip(),
            error=self._error,
            finalized=False,
        )

    def finish(self, *, timeout_s: float) -> StreamingAsrResult:
        finalized = False
        if self._stream_session is not None and self._error is None:
            try:
                events = self._stream_session.finish(timeout_s=timeout_s)
                finalized = any(event.kind == "end" for event in events)
                self._consume_events(events)
            except Exception as exc:
                self._error = str(exc)

        text = self._final_text.strip() or self._partial_text.strip()
        return StreamingAsrResult(
            text=text,
            language=self._result_language,
            partial_text=self._partial_text.strip(),
            error=self._error,
            finalized=finalized,
        )

    def _consume_events(self, events: list[WhisperStreamEvent]) -> None:
        for event in events:
            if event.language:
                self._result_language = event.language
            normalized_text = to_simplified_chinese_text(event.text)
            if event.kind == "partial" and normalized_text:
                self._partial_text = normalized_text
            elif event.kind == "final" and normalized_text:
                self._final_text = normalized_text


def finalize_timeout_seconds(*, audio_seconds: float | None = None, capture_timeout_s: float | None = None) -> float:
    basis_seconds = float(audio_seconds or capture_timeout_s or 10.0)
    return max(8.0, min(45.0, basis_seconds * 4.0 + 2.0))
