from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from pi_voice_terminal.core.contracts import SkillAction
from pi_voice_terminal.core.envelopes import (
    FocusCommandEnvelope,
    FocusEventEnvelope,
    FocusObservationEnvelope,
    TrackingCommandEnvelope,
    TrackingStateEnvelope,
)
from pi_voice_terminal.core.focus import (
    FocusLogWriter,
    FocusRules,
    FocusSession,
    FocusSessionStats,
    FocusState,
)
from pi_voice_terminal.core.local_intent import LocalIntentFastPath
from pi_voice_terminal.core.tracking import (
    DetectionBox,
    FocusTrackingCondition,
    FocusTrackingMonitor,
    FocusTrackingRules,
    ServoTracker,
    ServoTrackingConfig,
    SmoothedDetectionTracker,
    parse_tflite_detection_outputs,
)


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


def test_local_intent_starts_custom_focus_session() -> None:
    match = LocalIntentFastPath().match("开始 45 分钟专注", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [
        SkillAction(
            name="start_focus_session",
            arguments={"duration_minutes": 45, "mode": "deep_work"},
        )
    ]


def test_local_intent_starts_pomodoro_focus_session() -> None:
    match = LocalIntentFastPath().match("开始 25 分钟番茄钟", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [
        SkillAction(
            name="start_focus_session",
            arguments={"duration_minutes": 25, "mode": "pomodoro"},
        )
    ]


def test_local_intent_does_not_treat_learning_as_focus_command() -> None:
    matcher = LocalIntentFastPath()

    assert matcher.match("开始学习线性代数", session_id="s1") is None
    assert matcher.match("我要自习一会儿", session_id="s1") is None
    assert matcher.match("停止学习这个话题", session_id="s1") is None


def test_local_intent_focus_status_is_not_captured_by_device_status() -> None:
    match = LocalIntentFastPath().match("专注状态怎么样", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [SkillAction(name="query_focus_status", arguments={})]


def test_local_intent_can_emit_led_and_servo_actions_from_one_command() -> None:
    match = LocalIntentFastPath().match("打开红灯然后摆动舵机", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [
        SkillAction(name="set_led", arguments={"on": True, "color": "red"}),
        SkillAction(name="servo_wave", arguments={"count": 1}),
    ]


def test_local_intent_preserves_simple_device_action_order() -> None:
    match = LocalIntentFastPath().match("摆动舵机然后打开绿灯", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [
        SkillAction(name="servo_wave", arguments={"count": 1}),
        SkillAction(name="set_led", arguments={"on": True, "color": "green"}),
    ]


def test_local_intent_maps_servo_gestures_to_nod_and_shake() -> None:
    nod = LocalIntentFastPath().match("点头两下", session_id="s1")
    shake = LocalIntentFastPath().match("摇头", session_id="s1")

    assert nod is not None
    assert nod.dialog.actions == [SkillAction(name="servo_nod", arguments={"count": 2})]
    assert shake is not None
    assert shake.dialog.actions == [SkillAction(name="servo_shake", arguments={"count": 1})]


def test_local_intent_maps_watch_me_to_tracking_tool() -> None:
    start = LocalIntentFastPath().match("看着我", session_id="s1")
    stop = LocalIntentFastPath().match("别看我了", session_id="s1")
    stop_watch = LocalIntentFastPath().match("停止看着我", session_id="s1")

    assert start is not None
    assert start.dialog.reply_text == "好的，我会看着你。"
    assert start.dialog.actions == [
        SkillAction(name="start_tracking", arguments={"target_label": "face"})
    ]
    assert stop is not None
    assert stop.dialog.actions == [SkillAction(name="stop_tracking", arguments={})]
    assert stop_watch is not None
    assert stop_watch.dialog.actions == [SkillAction(name="stop_tracking", arguments={})]


def test_local_intent_defers_emotional_and_conditional_device_phrases() -> None:
    matcher = LocalIntentFastPath()

    assert matcher.match("你是不是不想看着我了", session_id="s1") is None
    assert matcher.match("如果你喜欢我就点头", session_id="s1") is None
    assert matcher.match("你能不能打开红灯", session_id="s1") is None
    assert matcher.match("打开红灯就行", session_id="s1") is not None


def test_focus_envelopes_round_trip() -> None:
    command = FocusCommandEnvelope(
        command="start",
        created_at_ms=100,
        duration_minutes=25,
        mode="pomodoro",
    )
    observation = FocusObservationEnvelope(
        created_at_ms=120,
        person_present=True,
        phone_present=False,
        person_distance_cm=48.2,
        confidence=0.7,
    )

    assert FocusCommandEnvelope.from_json(command.to_json()).duration_minutes == 25
    parsed_observation = FocusObservationEnvelope.from_json(observation.to_json())
    assert parsed_observation.person_present is True
    assert parsed_observation.phone_present is False
    assert parsed_observation.person_distance_cm == 48.2


def test_focus_session_counts_phone_missing_after_grace() -> None:
    session = FocusSession(
        focus_session_id="f1",
        target_minutes=1,
        started_at_ms=1000,
        rules=FocusRules(away_grace_seconds=10, phone_grace_seconds=5, recovery_seconds=0),
    )

    assert session.apply_observation(now_ms=1000, person_present=True, phone_present=True) == []
    assert session.state is FocusState.FOCUSING
    assert session.apply_observation(now_ms=2000, person_present=True, phone_present=False) == []
    events = session.apply_observation(now_ms=7000, person_present=True, phone_present=False)

    assert events == ["phone_missing"]
    assert session.state is FocusState.WARNING
    assert session.counters.phone_missing_count == 1


def test_servo_tracker_uses_center_error_deadband_and_max_step() -> None:
    tracker = ServoTracker(
        ServoTrackingConfig(
            frame_width=640,
            frame_height=480,
            pan_kp=-10.0,
            tilt_kp=-10.0,
            pan_deadband_px=55,
            tilt_deadband_px=45,
            pan_max_step=1.0,
            tilt_max_step=1.0,
        )
    )

    centered = tracker.update(
        DetectionBox(label="person", score=0.9, xmin=0.45, ymin=0.45, xmax=0.55, ymax=0.55)
    )
    off_center = tracker.update(
        DetectionBox(label="person", score=0.9, xmin=0.75, ymin=0.45, xmax=0.85, ymax=0.55)
    )

    assert centered.pan_delta == 0.0
    assert centered.tilt_delta == 0.0
    assert off_center.pan_delta == -1.0
    assert off_center.tilt_delta == 0.0


def test_lab07_tflite_parser_accepts_person_class_zero() -> None:
    import numpy as np

    outputs = [
        np.array([[[0.1, 0.2, 0.7, 0.8]]], dtype=np.float32),
        np.array([[0.0]], dtype=np.float32),
        np.array([[0.95]], dtype=np.float32),
        np.array([1.0], dtype=np.float32),
    ]

    detection = parse_tflite_detection_outputs(
        outputs,
        labels={0: "person"},
        target_label="person",
        threshold=0.6,
        min_area_ratio=0.01,
    )

    assert detection is not None
    assert detection.label == "person"
    assert detection.score == pytest.approx(0.95)


def test_detection_smoother_averages_and_holds_recent_face() -> None:
    smoother = SmoothedDetectionTracker(history_size=3, hold_frames=2)

    first = smoother.update(
        DetectionBox(label="face", score=0.8, xmin=0.40, ymin=0.40, xmax=0.60, ymax=0.60)
    )
    second = smoother.update(
        DetectionBox(label="face", score=0.8, xmin=0.44, ymin=0.40, xmax=0.64, ymax=0.60)
    )
    held = smoother.update(None)
    expired = smoother.update(None)
    expired = smoother.update(None)

    assert first is not None
    assert first.center_x == pytest.approx(0.50)
    assert second is not None
    assert second.center_x == pytest.approx(0.52)
    assert held is not None
    assert held.center_x == pytest.approx(second.center_x)
    assert expired is None


def test_tracking_state_drives_focus_away_unstable_and_recovery() -> None:
    monitor = FocusTrackingMonitor(
        FocusTrackingRules(
            lost_grace_frames=2,
            unstable_grace_frames=2,
            stable_recovery_frames=2,
            large_motion_step_degrees=0.5,
        )
    )
    session = FocusSession(
        focus_session_id="f1",
        target_minutes=1,
        started_at_ms=1000,
        rules=FocusRules(away_grace_seconds=0, recovery_seconds=0, unstable_grace_seconds=0),
    )

    stable_state = TrackingStateEnvelope(
        created_at_ms=1000,
        enabled=True,
        tracking_active=True,
        target_label="person",
        pan_angle=0.0,
        tilt_angle=-80.0,
        stable_target_frames=2,
        missed_frames=0,
        last_detection_label="person",
    )
    decision = monitor.update(stable_state)
    events = session.apply_tracking_condition(
        now_ms=1000,
        person_present=decision.person_present,
        target_stable=decision.condition is not FocusTrackingCondition.UNSTABLE,
    )
    assert session.state is FocusState.FOCUSING
    assert "finished" not in events

    for index in range(2):
        decision = monitor.update(
            TrackingStateEnvelope(
                created_at_ms=2000 + index,
                enabled=True,
                tracking_active=True,
                target_label="person",
                pan_angle=0.0,
                tilt_angle=-80.0,
                stable_target_frames=0,
                missed_frames=index + 1,
                last_detection_label=None,
            )
        )
    events = session.apply_tracking_condition(
        now_ms=3000,
        person_present=decision.person_present,
        target_stable=decision.condition is not FocusTrackingCondition.UNSTABLE,
    )
    assert "away" in events
    assert session.state is FocusState.WARNING

    monitor.reset()
    session.resume(4000)
    for pan_angle in (0.0, 1.0):
        decision = monitor.update(
            TrackingStateEnvelope(
                created_at_ms=4000,
                enabled=True,
                tracking_active=True,
                target_label="person",
                pan_angle=pan_angle,
                tilt_angle=-80.0,
                stable_target_frames=0,
                missed_frames=0,
                last_detection_label="person",
            )
        )
    events = session.apply_tracking_condition(
        now_ms=5000,
        person_present=decision.person_present,
        target_stable=decision.condition is not FocusTrackingCondition.UNSTABLE,
    )
    assert "unstable" in events

    monitor.reset()
    for stable_frames in (2, 3):
        decision = monitor.update(
            TrackingStateEnvelope(
                created_at_ms=6000 + stable_frames,
                enabled=True,
                tracking_active=True,
                target_label="person",
                pan_angle=0.0,
                tilt_angle=-80.0,
                stable_target_frames=stable_frames,
                missed_frames=0,
                last_detection_label="person",
            )
        )
    events = session.apply_tracking_condition(
        now_ms=7000,
        person_present=decision.person_present,
        target_stable=decision.condition is not FocusTrackingCondition.UNSTABLE,
    )
    assert "recovered" in events
    assert session.state is FocusState.FOCUSING


def test_focus_log_writer_appends_jsonl(tmp_path: Path) -> None:
    session = FocusSession(focus_session_id="f1", target_minutes=1, started_at_ms=1000)
    stats = session.stop(2000)
    log_path = tmp_path / "focus_sessions.jsonl"

    FocusLogWriter(str(log_path)).append(stats)

    assert '"focus_session_id": "f1"' in log_path.read_text(encoding="utf-8")


def test_focus_guardian_led_commands_are_deduplicated() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.focus_guardian_node import FocusGuardianNode

    published: list[str] = []
    node = object.__new__(FocusGuardianNode)
    node._session = None
    node._current_led_color = None
    node._tool_call_publisher = type(
        "Publisher",
        (),
        {"publish": lambda self, msg: published.append(msg.data)},
    )()

    node._set_led("green")
    node._set_led("green")
    node._set_led("red")
    node._set_led("red")
    node._set_led(None)
    node._set_led(None)

    assert len(published) == 3
    assert '"color": "green"' in published[0]
    assert '"color": "red"' in published[1]
    assert '"on": false' in published[2]


def test_focus_guardian_uses_configured_tracking_target_label() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.focus_guardian_node import FocusGuardianNode

    published: list[str] = []
    node = object.__new__(FocusGuardianNode)
    node._config = type(
        "Config",
        (),
        {
            "focus_away_grace_seconds": 10,
            "focus_phone_grace_seconds": 5,
            "focus_recovery_seconds": 0,
            "focus_tracking_target_label": "face",
        },
    )()
    node._tracking_monitor = type("Monitor", (), {"reset": lambda self: None})()
    node._tracking_command_publisher = type(
        "Publisher",
        (),
        {"publish": lambda self, msg: published.append(msg.data)},
    )()
    node._state_publisher = type("Publisher", (), {"publish": lambda self, msg: None})()
    node._event_publisher = type("Publisher", (), {"publish": lambda self, msg: None})()
    node._tts_publisher = type("Publisher", (), {"publish": lambda self, msg: None})()
    node._tool_call_publisher = type("Publisher", (), {"publish": lambda self, msg: None})()
    node._current_led_color = None
    node._session = None

    node._start_session(duration_minutes=1, mode="deep_work")

    assert len(published) == 1
    assert TrackingCommandEnvelope.from_json(published[0]).target_label == "face"


def test_focus_guardian_finished_event_includes_sync_stats() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.focus_guardian_node import FocusGuardianNode

    published: list[str] = []
    node = object.__new__(FocusGuardianNode)
    node._session = None
    node._event_publisher = type(
        "Publisher",
        (),
        {"publish": lambda self, msg: published.append(msg.data)},
    )()

    node._emit_event(
        "finished",
        "info",
        "done",
        stats=FocusSessionStats(
            focus_session_id="focus-1",
            target_minutes=45,
            started_at_ms=1000,
            ended_at_ms=3000,
            effective_seconds=2400,
            away_count=1,
            phone_missing_count=2,
            unstable_count=3,
        ),
    )

    event = FocusEventEnvelope.from_json(published[0])
    assert event.focus_session_id == "focus-1"
    assert event.score == 54
    assert event.started_at_ms == 1000
    assert event.ended_at_ms == 3000
    assert event.target_minutes == 45
    assert event.effective_seconds == 2400
    assert event.away_count == 1
    assert event.phone_missing_count == 2
    assert event.unstable_count == 3


def test_yunet_face_detector_parses_largest_face() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.vision_tracking_node import PersonFaceDetector

    class FakeFaceDetector:
        def __init__(self) -> None:
            self.input_size: tuple[int, int] | None = None

        def setInputSize(self, size: tuple[int, int]) -> None:
            self.input_size = size

        def detect(self, frame):
            import numpy as np

            return 1, np.array(
                [
                    [10, 10, 20, 20, 0, 0, 0, 0, 0, 0, 0.95],
                    [50, 40, 80, 80, 0, 0, 0, 0, 0, 0, 0.8],
                ],
                dtype=np.float32,
            )

    detector = object.__new__(PersonFaceDetector)
    detector._face_detector = FakeFaceDetector()
    detector._threshold = 0.6
    detector._min_area_ratio = 0.001

    import numpy as np

    detection = detector._detect_face_yunet(np.zeros((200, 200, 3), dtype=np.uint8))

    assert detection is not None
    assert detection.label == "face"
    assert detection.score == pytest.approx(0.8)
    assert detection.xmin == pytest.approx(0.25)
    assert detection.ymin == pytest.approx(0.2)
    assert detection.xmax == pytest.approx(0.65)
    assert detection.ymax == pytest.approx(0.6)


def test_tracking_servo_adapter_publishes_wave_command() -> None:
    from pi_voice_terminal.adapters.servo_adapter import TrackingServoAdapter

    commands: list[TrackingCommandEnvelope] = []
    adapter = TrackingServoAdapter(commands.append)

    message = adapter.wave(2)

    assert message == "servo wave requested x2"
    assert len(commands) == 1
    assert commands[0].command == "wave"
    assert commands[0].count == 2
    assert commands[0].reason == "servo_wave_tool"


def test_tracking_servo_adapter_publishes_nod_and_shake_commands() -> None:
    from pi_voice_terminal.adapters.servo_adapter import TrackingServoAdapter

    commands: list[TrackingCommandEnvelope] = []
    adapter = TrackingServoAdapter(commands.append)

    shake_message = adapter.shake(2)
    nod_message = adapter.nod()

    assert shake_message == "servo shake requested x2"
    assert nod_message == "servo nod requested x2"
    assert [command.command for command in commands] == ["shake", "nod"]
    assert [command.reason for command in commands] == ["servo_shake_tool", "servo_nod_tool"]
    assert commands[1].count == 2


def test_tracking_servo_adapter_publishes_tracking_commands() -> None:
    from pi_voice_terminal.adapters.servo_adapter import TrackingServoAdapter

    commands: list[TrackingCommandEnvelope] = []
    adapter = TrackingServoAdapter(commands.append)

    start_message = adapter.start_tracking("face")
    stop_message = adapter.stop_tracking()

    assert start_message == "tracking started for face"
    assert stop_message == "tracking stopped"
    assert [command.command for command in commands] == ["start", "stop"]
    assert commands[0].target_label == "face"
    assert [command.reason for command in commands] == [
        "start_tracking_tool",
        "stop_tracking_tool",
    ]


def test_vision_tracking_node_executes_servo_wave(monkeypatch) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes import vision_tracking_node as module
    from pi_voice_terminal.nodes.vision_tracking_node import VisionTrackingNode

    class FakeRig:
        attached = False

        def __init__(self) -> None:
            self.angles: list[tuple[float, float]] = []

        def set_angles(self, *, pan_angle: float, tilt_angle: float) -> None:
            self.attached = True
            self.angles.append((pan_angle, tilt_angle))

    published: list[str] = []
    rig = FakeRig()
    monkeypatch.setattr(module, "sleep", lambda seconds: None)

    node = object.__new__(VisionTrackingNode)
    node._config = type("Config", (), {"focus_enabled": True})()
    node._tracker = ServoTracker(ServoTrackingConfig(pan_initial_angle=0.0, tilt_initial_angle=-80.0))
    node._servo_rig = rig
    node._enabled = False
    node._target_label = "person"
    node._stable_target_frames = 0
    node._missed_frames = 0
    node._last_detection_label = None
    node._last_seen_at_ms = None
    node._error = None
    node._publisher = type(
        "Publisher",
        (),
        {"publish": lambda self, msg: published.append(msg.data)},
    )()

    node._handle_command(
        type(
            "Msg",
            (),
            {
                "data": TrackingCommandEnvelope(
                    command="wave",
                    created_at_ms=100,
                    count=1,
                ).to_json()
            },
        )()
    )

    assert len(rig.angles) == 4
    assert rig.angles[0][0] < 0
    assert rig.angles[1][0] > 0
    assert rig.angles[-1] == (0.0, -80.0)
    assert any("servo wave completed x1" in item for item in published)


def test_vision_tracking_node_executes_distinct_nod_and_shake(monkeypatch) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes import vision_tracking_node as module
    from pi_voice_terminal.nodes.vision_tracking_node import VisionTrackingNode

    class FakeRig:
        attached = False

        def __init__(self) -> None:
            self.angles: list[tuple[float, float]] = []

        def set_angles(self, *, pan_angle: float, tilt_angle: float) -> None:
            self.attached = True
            self.angles.append((pan_angle, tilt_angle))

    published: list[str] = []
    monkeypatch.setattr(module, "sleep", lambda seconds: None)

    node = object.__new__(VisionTrackingNode)
    node._config = type("Config", (), {"focus_enabled": True})()
    node._tracker = ServoTracker(ServoTrackingConfig(pan_initial_angle=0.0, tilt_initial_angle=-80.0))
    node._servo_rig = FakeRig()
    node._enabled = False
    node._target_label = "person"
    node._stable_target_frames = 0
    node._missed_frames = 0
    node._last_detection_label = None
    node._last_seen_at_ms = None
    node._error = None
    node._publisher = type(
        "Publisher",
        (),
        {"publish": lambda self, msg: published.append(msg.data)},
    )()

    node._handle_command(
        type(
            "Msg",
            (),
            {
                "data": TrackingCommandEnvelope(
                    command="shake",
                    created_at_ms=100,
                    count=1,
                ).to_json()
            },
        )()
    )
    shake_angles = list(node._servo_rig.angles)

    node._servo_rig = FakeRig()
    node._handle_command(
        type(
            "Msg",
            (),
            {
                "data": TrackingCommandEnvelope(
                    command="nod",
                    created_at_ms=100,
                    count=1,
                ).to_json()
            },
        )()
    )
    nod_angles = list(node._servo_rig.angles)

    assert any(pan != 0.0 and tilt == -80.0 for pan, tilt in shake_angles)
    assert any(pan == 0.0 and tilt != -80.0 for pan, tilt in nod_angles)
    assert any("servo shake completed x1" in item for item in published)
    assert any("servo nod completed x1" in item for item in published)
