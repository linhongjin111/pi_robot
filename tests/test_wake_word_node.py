from __future__ import annotations

import sys
import types
from threading import Lock
from time import monotonic
from types import SimpleNamespace

from pi_voice_terminal.core.envelopes import PlaybackStateEnvelope, TtsRequestEnvelope


def _install_ros_message_stubs() -> None:
    if "std_msgs" in sys.modules:
        return
    std_msgs = types.ModuleType("std_msgs")
    std_msgs_msg = types.ModuleType("std_msgs.msg")
    std_msgs_msg.String = type(
        "String",
        (),
        {"__init__": lambda self, data="": setattr(self, "data", data)},
    )
    sys.modules["std_msgs"] = std_msgs
    sys.modules["std_msgs.msg"] = std_msgs_msg


def _string_message(data: str):
    from std_msgs.msg import String

    return String(data=data)


def _build_node():
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.wake_word_node import WakeWordNode

    node = object.__new__(WakeWordNode)
    node._config = SimpleNamespace(
        wake_word_playback_suppress_ms=3000,
        barge_in_enabled=False,
    )
    node._playback_lock = Lock()
    node._playback_active = False
    node._playback_suppressed_until = 0.0
    node._pending_tts_requests = 0
    node._pending_tts_deadline = 0.0
    node._playback_started = False
    node._noise_suppressed_until = 0.0
    node.get_logger = lambda: type(
        "Logger",
        (),
        {"warning": lambda self, msg: None, "info": lambda self, msg: None},
    )()
    return node


def _tts_request(session_id: str) -> str:
    return TtsRequestEnvelope(
        session_id=session_id,
        text="测试",
        created_at_ms=1000,
        session_started_at_ms=1000,
    ).to_json()


def _playback_state(session_id: str, state: str) -> str:
    return PlaybackStateEnvelope(
        session_id=session_id,
        state=state,
        created_at_ms=1000,
        session_started_at_ms=1000,
        latency_ms=0,
    ).to_json()


def test_pending_tts_keeps_wake_suppressed_after_previous_playback_completes() -> None:
    node = _build_node()

    node._handle_tts_request(_string_message(_tts_request("reply")))
    node._handle_tts_request(_string_message(_tts_request("focus-summary")))
    node._handle_playback_state(_string_message(_playback_state("reply", "completed")))

    assert node._pending_tts_requests == 1
    assert node._playback_active is True
    assert node._wake_detection_suppressed() is True


def test_stale_pending_tts_gate_expires_after_idle() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.core.envelopes import AssistantStateEnvelope

    node = _build_node()
    node._reset_detectors = lambda: None
    node._handle_tts_request(_string_message(_tts_request("discarded-reply")))
    node._handle_assistant_state(
        _string_message(
            AssistantStateEnvelope(
                session_id=None,
                state_from="SPEAKING",
                state_to="IDLE",
                reason="reply_complete",
                created_at_ms=1000,
            ).to_json()
        )
    )
    node._pending_tts_deadline = monotonic() - 0.1
    node._playback_suppressed_until = 0.0

    assert node._wake_detection_suppressed() is False
    assert node._pending_tts_requests == 0
    assert node._playback_active is False


def test_speaking_state_blocks_capture_until_state_transition() -> None:
    node = _build_node()
    node._assistant_state = "SPEAKING"
    node._assistant_state_changed_at = monotonic() - 10.0
    node._handoff_blocked_until = 0.0
    node._reset_detectors = lambda: None

    assert node._capture_blocked() is True
    assert node._assistant_state == "SPEAKING"


def test_idle_state_does_not_clear_pending_playback_suppression() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.core.envelopes import AssistantStateEnvelope

    node = _build_node()
    node._reset_detectors = lambda: None
    node._handle_tts_request(_string_message(_tts_request("focus-summary")))

    node._handle_assistant_state(
        _string_message(
            AssistantStateEnvelope(
                session_id=None,
                state_from="SPEAKING",
                state_to="IDLE",
                reason="reply_complete",
                created_at_ms=1000,
            ).to_json()
        )
    )

    assert node._playback_active is True
    assert node._wake_detection_suppressed() is True
