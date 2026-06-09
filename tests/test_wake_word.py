import math
import sys
import types
from threading import Lock

from pi_voice_terminal.core.envelopes import AssistantStateEnvelope
from pi_voice_terminal.core.audio import VoiceWindow, collect_voiced_segments
from pi_voice_terminal.core.state_machine import (
    AssistantState,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
)
from pi_voice_terminal.core.wake_word import (
    classify_wake_text,
    looks_like_non_speech_text,
    strip_wake_phrase,
)


def test_strip_wake_phrase_returns_remaining_command() -> None:
    assert strip_wake_phrase("小派你好，打开客厅灯", "小派你好") == "打开客厅灯"
    assert strip_wake_phrase("小派你好啊 打开风扇", "小派你好") == "打开风扇"
    assert strip_wake_phrase("打开客厅灯", "小派你好") == ""


def test_classify_wake_text_distinguishes_followup_and_inline_command() -> None:
    wake_only = classify_wake_text("小派你好", "小派你好", min_command_chars=1)
    assert wake_only.detected is True
    assert wake_only.command_text == ""
    assert wake_only.needs_followup_audio is True

    inline_command = classify_wake_text("小派你好，打开客厅灯", "小派你好", min_command_chars=1)
    assert inline_command.detected is True
    assert inline_command.command_text == "打开客厅灯"
    assert inline_command.needs_followup_audio is False

    miss = classify_wake_text("打开客厅灯", "小派你好", min_command_chars=1)
    assert miss.detected is False


def test_classify_wake_text_accepts_alias_and_fuzzy_prefixes() -> None:
    alias_match = classify_wake_text(
        "我怕你好，帮我打开绿色的灯",
        "小派你好",
        min_command_chars=1,
        aliases=("我怕你好", "我怕"),
    )
    assert alias_match.detected is True
    assert alias_match.command_text == "帮我打开绿色的灯"
    assert alias_match.match_mode == "alias"

    fuzzy_match = classify_wake_text(
        "小派你号，帮我打开蓝色的灯",
        "小派你好",
        min_command_chars=1,
        max_edit_distance=1,
    )
    assert fuzzy_match.detected is True
    assert fuzzy_match.command_text == "帮我打开蓝色的灯"
    assert fuzzy_match.match_mode == "fuzzy"


def test_classify_wake_text_does_not_fuzzy_match_too_short_alias() -> None:
    miss = classify_wake_text(
        "我怕帮你打开绿色的灯",
        "小派你好",
        min_command_chars=1,
        aliases=("我怕",),
        max_edit_distance=1,
    )

    assert miss.detected is False


def test_looks_like_non_speech_text_detects_caption_like_outputs() -> None:
    assert looks_like_non_speech_text("(字幕:J Chong)") is True
    assert looks_like_non_speech_text("(拍攝)") is True
    assert looks_like_non_speech_text("小派你好，打开绿灯") is False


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


def test_wake_listener_idle_state_preserves_playback_gate() -> None:
    if "std_msgs" not in sys.modules:
        std_msgs = types.ModuleType("std_msgs")
        std_msgs_msg = types.ModuleType("std_msgs.msg")
        std_msgs_msg.String = type("String", (), {})
        sys.modules["std_msgs"] = std_msgs
        sys.modules["std_msgs.msg"] = std_msgs_msg

    from pi_voice_terminal.nodes.wake_word_node import WakeWordNode

    node = object.__new__(WakeWordNode)
    node._assistant_state = "SPEAKING"
    node._assistant_state_changed_at = 1.0
    node._handoff_blocked_until = 99.0
    node._playback_active = True
    node._playback_suppressed_until = 99.0
    node._playback_lock = Lock()
    node._pending_tts_requests = 1
    node._pending_tts_deadline = 99.0
    node._playback_started = True
    node._noise_suppressed_until = 99.0
    reset_calls = []

    def record_reset() -> None:
        reset_calls.append("reset")

    node._reset_detectors = record_reset

    node._handle_assistant_state(
        type(
            "Msg",
            (),
            {
                "data": AssistantStateEnvelope(
                    session_id=None,
                    state_from="SPEAKING",
                    state_to="IDLE",
                    reason="playback_complete",
                    created_at_ms=123,
                ).to_json()
            },
        )()
    )

    assert node._assistant_state == "IDLE"
    assert node._handoff_blocked_until == 0.0
    assert node._playback_active is True
    assert node._playback_suppressed_until == 99.0
    assert node._noise_suppressed_until == 0.0
    assert len(reset_calls) == 1


def _window(rms: float, duration_ms: int = 32, sample_count: int = 512) -> VoiceWindow:
    amplitude = max(0, min(32000, int(rms * math.sqrt(2))))
    sample = amplitude.to_bytes(2, "little", signed=True)
    return VoiceWindow(
        pcm_bytes=sample * sample_count,
        rms=rms,
        duration_ms=duration_ms,
    )
