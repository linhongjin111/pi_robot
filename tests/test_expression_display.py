import pytest

from pi_voice_terminal.adapters.display_adapter import render_custom_face_expression, render_face_expression
from pi_voice_terminal.adapters.face_display_command_adapter import FaceDisplayCommandAdapter
from pi_voice_terminal.boards.rpi4_voice_hat import Rpi4VoiceHatBoardProfile
from pi_voice_terminal.core.capability_registry import CapabilityValidationError
from pi_voice_terminal.core.envelopes import DisplayCommandEnvelope
from pi_voice_terminal.core.face_expression import (
    FaceExpressionRuntime,
    normalize_custom_face_spec,
    normalize_face_expression,
)
from pi_voice_terminal.core.tool_hub import ToolHub
from pi_voice_terminal.core.capability_registry import default_capability_registry
from pi_voice_terminal.core.contracts import SkillAction


def test_face_expression_runtime_tracks_assistant_and_playback_states() -> None:
    runtime = FaceExpressionRuntime()

    assert runtime.apply_assistant_state("LISTENING") == "listening"
    assert runtime.apply_assistant_state("THINKING") == "thinking"
    assert runtime.apply_playback_state("playing") == "speaking"
    assert runtime.apply_playback_state("failed") == "error"
    assert runtime.apply_playback_state("completed") == "thinking"


def test_playback_complete_restores_listening_expression_when_still_listening() -> None:
    runtime = FaceExpressionRuntime()

    assert runtime.apply_assistant_state("LISTENING") == "listening"
    assert runtime.apply_playback_state("playing") == "speaking"
    assert runtime.apply_playback_state("completed") == "listening"


def test_wake_event_is_short_override_not_permanent_base_state() -> None:
    runtime = FaceExpressionRuntime()
    runtime.apply_assistant_state("LISTENING")

    assert runtime.apply_wake_event(now_ms=1000, duration_ms=500) == "surprised"
    assert runtime.tick(now_ms=1200) == "surprised"
    assert runtime.tick(now_ms=1600) == "listening"


def test_face_expression_override_expires_back_to_base_state() -> None:
    runtime = FaceExpressionRuntime()
    runtime.apply_assistant_state("LISTENING")

    assert runtime.set_override("happy", now_ms=1000, duration_ms=500) == "happy"
    assert runtime.tick(now_ms=1200) == "happy"
    assert runtime.tick(now_ms=1600) == "listening"


def test_face_expression_aliases_normalize() -> None:
    assert normalize_face_expression("开心") == "happy"
    assert normalize_face_expression("talking") == "speaking"
    assert normalize_face_expression("missing") is None


def test_ssd1306_expression_frame_matches_display_buffer_size() -> None:
    frame = render_face_expression("speaking", width=128, height=64, frame_index=2)

    assert len(frame) == 128 * 8
    assert any(byte != 0 for byte in frame)


def test_listening_expression_is_visually_distinct_and_animated() -> None:
    neutral = render_face_expression("neutral", width=128, height=64, frame_index=2)
    listening = render_face_expression("listening", width=128, height=64, frame_index=2)
    listening_next = render_face_expression("listening", width=128, height=64, frame_index=8)

    assert listening != neutral
    assert listening != listening_next
    assert sum(1 for a, b in zip(neutral, listening) if a != b) > 40


def test_custom_face_spec_normalizes_and_renders_animated_frame() -> None:
    spec = normalize_custom_face_spec(
        {
            "eyes": "sparkle",
            "mouth": "omega",
            "eyebrows": "raised",
            "cheeks": True,
            "decoration": "sweat",
            "animation": "pulse",
        }
    )

    assert spec is not None
    assert spec.eyes == "sparkle"
    frame = render_custom_face_expression(spec, width=128, height=64, frame_index=2)
    next_frame = render_custom_face_expression(spec, width=128, height=64, frame_index=14)

    assert len(frame) == 128 * 8
    assert any(byte != 0 for byte in frame)
    assert frame != next_frame


def test_tool_hub_publishes_face_expression_command() -> None:
    published: list[DisplayCommandEnvelope] = []

    class FakeSystemAdapter:
        def query_status_text(self) -> str:
            return '{"ok":true}'

        def close(self) -> None:
            return None

    class FakeLedAdapter:
        def set_color(self, color: str) -> None:
            del color

        def off(self) -> None:
            return None

        def close(self) -> None:
            return None

    class FakeServoAdapter:
        def close(self) -> None:
            return None

    class FakeFocusAdapter:
        def close(self) -> None:
            return None

    hub = ToolHub(
        registry=default_capability_registry(),
        board_profile=Rpi4VoiceHatBoardProfile(),
        adapters={
            "system": FakeSystemAdapter(),
            "gpio": FakeLedAdapter(),
            "face_display": FaceDisplayCommandAdapter(published.append),
            "servo": FakeServoAdapter(),
            "focus": FakeFocusAdapter(),
        },
    )

    receipt = hub.execute_skill_action(
        SkillAction(
            name="set_face_expression",
            arguments={"expression": "happy", "duration_ms": 1500},
        ),
        session_id="s1",
    )

    assert receipt.ok is True
    assert receipt.name == "set_face_expression"
    assert published[0].session_id == "s1"
    assert published[0].expression == "happy"
    assert published[0].duration_ms == 1500

    hub.close()


def test_tool_hub_publishes_custom_face_command() -> None:
    published: list[DisplayCommandEnvelope] = []

    class FakeSystemAdapter:
        def query_status_text(self) -> str:
            return '{"ok":true}'

        def close(self) -> None:
            return None

    class FakeLedAdapter:
        def set_color(self, color: str) -> None:
            del color

        def off(self) -> None:
            return None

        def close(self) -> None:
            return None

    class FakeServoAdapter:
        def close(self) -> None:
            return None

    class FakeFocusAdapter:
        def close(self) -> None:
            return None

    hub = ToolHub(
        registry=default_capability_registry(),
        board_profile=Rpi4VoiceHatBoardProfile(),
        adapters={
            "system": FakeSystemAdapter(),
            "gpio": FakeLedAdapter(),
            "face_display": FaceDisplayCommandAdapter(published.append),
            "servo": FakeServoAdapter(),
            "focus": FakeFocusAdapter(),
        },
    )

    receipt = hub.execute_skill_action(
        SkillAction(
            name="set_face_expression",
            arguments={
                "mode": "custom",
                "face": {
                    "eyes": "heart",
                    "mouth": "smile",
                    "eyebrows": "raised",
                    "cheeks": True,
                    "animation": "pulse",
                },
                "duration_ms": 2500,
            },
        ),
        session_id="s2",
    )

    assert receipt.ok is True
    assert published[0].mode == "custom"
    assert published[0].expression == ""
    assert published[0].duration_ms == 2500
    assert published[0].face == {
        "eyes": "heart",
        "mouth": "smile",
        "eyebrows": "raised",
        "cheeks": True,
        "decoration": "none",
        "animation": "pulse",
    }

    hub.close()


def test_custom_face_command_rejects_unsupported_face_fields() -> None:
    registry = default_capability_registry()

    with pytest.raises(CapabilityValidationError, match="eyes"):
        registry.normalize_legacy_action_arguments(
            "set_face_expression",
            {"mode": "custom", "face": {"eyes": "triangle"}},
        )
