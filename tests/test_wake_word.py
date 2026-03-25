import math

from pi_voice_terminal.core.audio import VoiceWindow, collect_voiced_segments
from pi_voice_terminal.core.state_machine import (
    AssistantState,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
)
from pi_voice_terminal.core.wake_word import classify_wake_text, strip_wake_phrase


def test_strip_wake_phrase_returns_remaining_command() -> None:
    assert strip_wake_phrase("小派，打开客厅灯", "小派") == "打开客厅灯"
    assert strip_wake_phrase("小派 打开风扇", "小派") == "打开风扇"
    assert strip_wake_phrase("打开客厅灯", "小派") == ""


def test_classify_wake_text_distinguishes_followup_and_inline_command() -> None:
    wake_only = classify_wake_text("小派", "小派", min_command_chars=1)
    assert wake_only.detected is True
    assert wake_only.command_text == ""
    assert wake_only.needs_followup_audio is True

    inline_command = classify_wake_text("小派，打开客厅灯", "小派", min_command_chars=1)
    assert inline_command.detected is True
    assert inline_command.command_text == "打开客厅灯"
    assert inline_command.needs_followup_audio is False

    miss = classify_wake_text("打开客厅灯", "小派", min_command_chars=1)
    assert miss.detected is False


def test_collect_voiced_segments_builds_one_segment_from_voice_burst() -> None:
    windows = [
        _window(rms=10),
        _window(rms=20),
        _window(rms=600),
        _window(rms=700),
        _window(rms=30),
        _window(rms=20),
    ]

    segments = collect_voiced_segments(
        windows,
        rms_threshold=450,
        preroll_windows=1,
        trailing_silence_windows=1,
    )

    assert len(segments) == 1
    assert len(segments[0]) == 3 * len(windows[0].pcm_bytes)


def test_state_machine_can_start_from_idle_when_wake_word_asr_arrives() -> None:
    machine = SessionStateMachine()

    machine.handle(SessionEvent(SessionEventType.START_LISTENING, session_id="wake-1"))
    machine.handle(SessionEvent(SessionEventType.END_OF_SPEECH, session_id="wake-1"))
    machine.handle(SessionEvent(SessionEventType.START_ASR, session_id="wake-1"))
    transition = machine.handle(SessionEvent(SessionEventType.ASR_COMPLETE, session_id="wake-1"))

    assert transition.state_to is AssistantState.THINKING


def _window(rms: float, duration_ms: int = 32, sample_count: int = 512) -> VoiceWindow:
    amplitude = max(0, min(32000, int(rms * math.sqrt(2))))
    sample = amplitude.to_bytes(2, "little", signed=True)
    return VoiceWindow(
        pcm_bytes=sample * sample_count,
        rms=rms,
        duration_ms=duration_ms,
    )
