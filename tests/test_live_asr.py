from pi_voice_terminal.core.clients import WhisperStreamEvent
from pi_voice_terminal.core.live_asr import StreamingAsrSession


def test_streaming_asr_session_collects_partial_and_final_text() -> None:
    session = StreamingAsrSession(
        whisper=_FakeWhisperClient(
            stream=_FakeStreamSession(
                drain_events=[
                    [WhisperStreamEvent(kind="partial", text="打开", language="zh")],
                    [WhisperStreamEvent(kind="partial", text="打开客厅灯", language="zh")],
                ],
                finish_events=[
                    WhisperStreamEvent(kind="final", text="打开客厅灯", language="zh"),
                    WhisperStreamEvent(kind="end", text="", language="zh"),
                ],
            )
        ),
        language="zh",
        sample_rate_hz=16000,
        channels=1,
        require_streaming=True,
    )

    session.open()
    session.send_audio(b"\x00\x00" * 320)
    session.poll()
    current = session.poll()
    final = session.finish(timeout_s=5.0)
    session.close()

    assert current.partial_text == "打开客厅灯"
    assert final.text == "打开客厅灯"
    assert final.language == "zh"
    assert final.finalized is True


def test_streaming_asr_session_uses_partial_when_final_missing() -> None:
    session = StreamingAsrSession(
        whisper=_FakeWhisperClient(
            stream=_FakeStreamSession(
                drain_events=[[WhisperStreamEvent(kind="partial", text="打开窗帘", language="zh")]],
                finish_events=[],
            )
        ),
        language="zh",
        sample_rate_hz=16000,
        channels=1,
        require_streaming=True,
    )

    session.open()
    session.send_audio(b"\x00\x00" * 320)
    session.poll()
    final = session.finish(timeout_s=5.0)
    session.close()

    assert final.text == "打开窗帘"
    assert final.partial_text == "打开窗帘"


def test_streaming_asr_session_normalizes_traditional_chinese_to_simplified() -> None:
    session = StreamingAsrSession(
        whisper=_FakeWhisperClient(
            stream=_FakeStreamSession(
                drain_events=[[WhisperStreamEvent(kind="partial", text="大開紅色的燈", language="zh")]],
                finish_events=[
                    WhisperStreamEvent(kind="final", text="大開紅色的燈", language="zh"),
                    WhisperStreamEvent(kind="end", text="", language="zh"),
                ],
            )
        ),
        language="zh",
        sample_rate_hz=16000,
        channels=1,
        require_streaming=True,
    )

    session.open()
    current = session.poll()
    final = session.finish(timeout_s=5.0)
    session.close()

    assert current.text == "大开红色的灯"
    assert final.text == "大开红色的灯"
    assert final.partial_text == "大开红色的灯"


def test_streaming_asr_session_raises_when_stream_required_and_open_fails() -> None:
    session = StreamingAsrSession(
        whisper=_FakeWhisperClient(error=RuntimeError("ws unavailable")),
        language="zh",
        sample_rate_hz=16000,
        channels=1,
        require_streaming=True,
    )

    try:
        session.open()
    except RuntimeError as exc:
        assert str(exc) == "ws unavailable"
    else:  # pragma: no cover
        raise AssertionError("expected streaming open to fail")


class _FakeWhisperClient:
    def __init__(self, stream=None, error: Exception | None = None) -> None:
        self._stream = stream
        self._error = error

    def stream_transcribe(self, *, language: str | None, sample_rate_hz: int, channels: int = 1):
        del language, sample_rate_hz, channels
        if self._error is not None:
            raise self._error
        return _FakeStreamContext(self._stream)


class _FakeStreamContext:
    def __init__(self, stream) -> None:
        self._stream = stream

    def __enter__(self):
        return self._stream

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeStreamSession:
    def __init__(self, *, drain_events: list[list[WhisperStreamEvent]], finish_events: list[WhisperStreamEvent]) -> None:
        self._drain_events = list(drain_events)
        self._finish_events = list(finish_events)
        self.audio_chunks: list[bytes] = []

    def send_audio(self, pcm_bytes: bytes) -> None:
        self.audio_chunks.append(pcm_bytes)

    def drain_events(self, *, timeout_s: float = 0.0) -> list[WhisperStreamEvent]:
        del timeout_s
        if not self._drain_events:
            return []
        return self._drain_events.pop(0)

    def finish(self, *, timeout_s: float | None = None) -> list[WhisperStreamEvent]:
        del timeout_s
        return list(self._finish_events)
