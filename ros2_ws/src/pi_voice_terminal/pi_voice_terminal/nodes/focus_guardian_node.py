from __future__ import annotations

from uuid import uuid4

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig
from ..core.envelopes import (
    FocusCommandEnvelope,
    FocusEventEnvelope,
    FocusObservationEnvelope,
    FocusStateEnvelope,
    ToolCallEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from ..core.focus import FocusLogWriter, FocusRules, FocusSession, FocusState
from ..core.topics import (
    ASSISTANT_FOCUS_COMMAND_TOPIC,
    ASSISTANT_FOCUS_EVENT_TOPIC,
    ASSISTANT_FOCUS_OBSERVATION_TOPIC,
    ASSISTANT_FOCUS_STATE_TOPIC,
    ASSISTANT_TOOL_CALL_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
)


class FocusGuardianNode(Node):
    def __init__(self) -> None:
        super().__init__("focus_guardian_node")
        self._config = EndpointConfig.from_env()
        self._session: FocusSession | None = None
        self._log_writer = FocusLogWriter(f"{self._config.assistant_log_dir}/focus_sessions.jsonl")
        self._state_publisher = self.create_publisher(String, ASSISTANT_FOCUS_STATE_TOPIC, 10)
        self._event_publisher = self.create_publisher(String, ASSISTANT_FOCUS_EVENT_TOPIC, 10)
        self._tts_publisher = self.create_publisher(String, ASSISTANT_TTS_TEXT_TOPIC, 10)
        self._tool_call_publisher = self.create_publisher(String, ASSISTANT_TOOL_CALL_TOPIC, 10)
        self._command_subscription = self.create_subscription(
            String, ASSISTANT_FOCUS_COMMAND_TOPIC, self._handle_command, 10
        )
        self._observation_subscription = self.create_subscription(
            String, ASSISTANT_FOCUS_OBSERVATION_TOPIC, self._handle_observation, 10
        )
        self._timer = self.create_timer(1.0, self._publish_state)
        self.get_logger().info("focus_guardian_node started.")

    def _handle_command(self, msg: String) -> None:
        command = FocusCommandEnvelope.from_json(msg.data)
        normalized = command.command.strip().lower()
        if normalized == "start":
            duration = command.duration_minutes or self._config.focus_default_minutes
            self._start_session(duration_minutes=duration, mode=command.mode)
            return
        if normalized == "pause":
            if self._session is not None:
                self._session.pause()
                self._set_led("blue")
                self._speak("专注已暂停。")
                self._emit_event("break_started", "info", "专注已暂停。")
            self._publish_state()
            return
        if normalized == "resume":
            if self._session is not None:
                self._session.resume(now_ms())
                self._set_led("blue")
                self._speak("继续专注，请确认手机已放回指定区域。")
                self._emit_event("resumed", "info", "继续专注。")
            self._publish_state()
            return
        if normalized == "stop":
            self._finish_session(stopped=True)
            return
        if normalized == "query":
            self._publish_state()
            self._speak(self._status_text())

    def _handle_observation(self, msg: String) -> None:
        if self._session is None or self._session.state in {FocusState.IDLE, FocusState.FINISHED}:
            return
        observation = FocusObservationEnvelope.from_json(msg.data)
        events = self._session.apply_observation(
            now_ms=observation.created_at_ms or now_ms(),
            person_present=observation.person_present,
            phone_present=observation.phone_present,
            snapshot_path=observation.snapshot_path,
        )
        if "away" in events:
            self._set_led("red")
            self._speak("检测到你离开座位，专注计时已暂停。")
            self._emit_event(
                "away",
                "critical",
                "检测到离开座位。",
                snapshot_path=observation.snapshot_path,
            )
        if "phone_missing" in events:
            self._set_led("red")
            self._speak("检测到手机不在指定区域，请放回手机托架。")
            self._emit_event(
                "phone_missing",
                "critical",
                "检测到手机不在指定区域。",
                snapshot_path=observation.snapshot_path,
            )
        if "recovered" in events:
            self._set_led("green")
            self._emit_event("recovered", "info", "专注状态已恢复。")
        if "finished" in events:
            self._finish_session(stopped=False)
            return
        if self._session.state is FocusState.FOCUSING:
            self._set_led("green")
        elif self._session.state is FocusState.WARNING:
            self._set_led("red")
        elif self._session.state is FocusState.PREPARING:
            self._set_led("blue")
        self._publish_state()

    def _start_session(self, *, duration_minutes: int, mode: str) -> None:
        session_id = uuid4().hex
        self._session = FocusSession(
            focus_session_id=session_id,
            target_minutes=duration_minutes,
            started_at_ms=now_ms(),
            rules=FocusRules(
                away_grace_seconds=self._config.focus_away_grace_seconds,
                phone_grace_seconds=self._config.focus_phone_grace_seconds,
                recovery_seconds=self._config.focus_recovery_seconds,
            ),
        )
        self._set_led("blue")
        self._speak(f"已开始 {duration_minutes} 分钟专注，请坐在桌前并把手机放到指定区域。")
        self._emit_event("started", "info", f"开始 {duration_minutes} 分钟专注，模式 {mode}。")
        self._publish_state()

    def _finish_session(self, *, stopped: bool) -> None:
        if self._session is None:
            self._speak("当前没有正在进行的专注任务。")
            return
        stats = self._session.stop(now_ms())
        self._log_writer.append(stats)
        summary = (
            f"本次专注{'已停止' if stopped else '已完成'}。目标 {stats.target_minutes} 分钟，"
            f"有效专注 {stats.effective_seconds // 60} 分钟，"
            f"离座 {stats.away_count} 次，手机移开 {stats.phone_missing_count} 次，"
            f"专注评分 {stats.score} 分。"
        )
        self._set_led("blue")
        self._speak(summary)
        self._emit_event("stopped" if stopped else "finished", "info", summary)
        self._publish_state()
        self._set_led(None)
        self._session = None

    def _publish_state(self) -> None:
        if self._session is None:
            envelope = FocusStateEnvelope(
                focus_session_id="",
                state=FocusState.IDLE.value,
                created_at_ms=now_ms(),
                message="暂无专注任务。",
            )
        else:
            payload = self._session.to_state_payload()
            envelope = FocusStateEnvelope(created_at_ms=now_ms(), **payload)
        self._state_publisher.publish(String(data=envelope.to_json()))

    def _emit_event(
        self,
        event_type: str,
        severity: str,
        message: str,
        *,
        snapshot_path: str | None = None,
    ) -> None:
        focus_session_id = self._session.focus_session_id if self._session is not None else ""
        self._event_publisher.publish(
            String(
                data=FocusEventEnvelope(
                    focus_session_id=focus_session_id,
                    event_type=event_type,
                    severity=severity,
                    message=message,
                    created_at_ms=now_ms(),
                    snapshot_path=snapshot_path,
                ).to_json()
            )
        )

    def _speak(self, text: str) -> None:
        session_id = self._session.focus_session_id if self._session is not None else uuid4().hex
        created_at_ms = now_ms()
        self._tts_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=session_id,
                    text=text,
                    created_at_ms=created_at_ms,
                    session_started_at_ms=created_at_ms,
                    is_final_chunk=True,
                ).to_json()
            )
        )

    def _set_led(self, color: str | None) -> None:
        session_id = self._session.focus_session_id if self._session is not None else uuid4().hex
        created_at_ms = now_ms()
        arguments: dict[str, object] = {"on": color is not None}
        if color is not None:
            arguments["color"] = color
        self._tool_call_publisher.publish(
            String(
                data=ToolCallEnvelope(
                    session_id=session_id,
                    created_at_ms=created_at_ms,
                    session_started_at_ms=created_at_ms,
                    actions=[{"name": "set_led", "arguments": arguments}],
                    source="focus_guardian_node",
                ).to_json()
            )
        )

    def _status_text(self) -> str:
        if self._session is None:
            return "当前没有正在进行的专注任务。"
        payload = self._session.to_state_payload()
        remaining_minutes = int(payload["remaining_seconds"]) // 60
        return (
            f"当前状态是{payload['state']}，剩余约 {remaining_minutes} 分钟，"
            f"有效专注 {int(payload['effective_seconds']) // 60} 分钟，"
            f"离座 {payload['away_count']} 次，手机移开 {payload['phone_missing_count']} 次。"
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = FocusGuardianNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
