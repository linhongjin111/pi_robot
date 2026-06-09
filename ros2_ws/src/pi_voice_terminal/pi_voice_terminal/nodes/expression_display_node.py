from __future__ import annotations

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..adapters.display_adapter import (
    NullFaceDisplayAdapter,
    Ssd1306I2cFaceDisplayAdapter,
)
from ..core.config import EndpointConfig
from ..core.envelopes import (
    ActionResultEnvelope,
    AssistantStateEnvelope,
    DisplayCommandEnvelope,
    PlaybackStateEnvelope,
    now_ms,
)
from ..core.face_expression import (
    CustomFaceSpec,
    FaceExpressionRuntime,
    normalize_custom_face_spec,
    normalize_face_expression,
)
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_DISPLAY_COMMAND_TOPIC,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_STATE_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)


class ExpressionDisplayNode(Node):
    def __init__(self) -> None:
        super().__init__("expression_display_node")
        self._config = EndpointConfig.from_env()
        self._runtime = FaceExpressionRuntime()
        self._display = self._build_display()
        self._frame_index = 0
        self._last_rendered: tuple[str, int] | None = None
        self._custom_face: CustomFaceSpec | None = None
        self._custom_face_until_ms = 0

        self._state_subscription = self.create_subscription(
            String,
            ASSISTANT_STATE_TOPIC,
            self._handle_assistant_state,
            10,
        )
        self._playback_subscription = self.create_subscription(
            String,
            ASSISTANT_PLAYBACK_STATE_TOPIC,
            self._handle_playback_state,
            10,
        )
        self._wake_subscription = self.create_subscription(
            String,
            ASSISTANT_WAKE_EVENT_TOPIC,
            self._handle_wake_event,
            10,
        )
        self._action_subscription = self.create_subscription(
            String,
            ASSISTANT_ACTION_RESULT_TOPIC,
            self._handle_action_result,
            10,
        )
        self._command_subscription = self.create_subscription(
            String,
            ASSISTANT_DISPLAY_COMMAND_TOPIC,
            self._handle_display_command,
            10,
        )
        self._timer = self.create_timer(1.0 / self._config.face_display_fps, self._tick)
        self.get_logger().info(
            "expression_display_node started; "
            f"enabled={self._config.face_display_enabled} "
            f"driver={self._config.face_display_driver} "
            f"i2c_bus={self._config.face_display_i2c_bus} "
            f"i2c_address=0x{self._config.face_display_i2c_address:02x}"
        )

    def destroy_node(self) -> bool:
        self._display.close()
        return super().destroy_node()

    def _build_display(self):
        if not self._config.face_display_enabled:
            return NullFaceDisplayAdapter()
        if self._config.face_display_driver != "ssd1306":
            self.get_logger().warning(
                f"unsupported face display driver {self._config.face_display_driver!r}; using null"
            )
            return NullFaceDisplayAdapter()
        try:
            return Ssd1306I2cFaceDisplayAdapter(
                bus=self._config.face_display_i2c_bus,
                address=self._config.face_display_i2c_address,
                width=self._config.face_display_width,
                height=self._config.face_display_height,
                brightness=self._config.face_display_brightness,
            )
        except Exception as exc:
            self.get_logger().warning(f"face display unavailable; using null adapter: {exc}")
            return NullFaceDisplayAdapter()

    def _handle_assistant_state(self, msg: String) -> None:
        envelope = AssistantStateEnvelope.from_json(msg.data)
        self._runtime.apply_assistant_state(envelope.state_to)
        self._render(force=True)

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        self._runtime.apply_playback_state(envelope.state)
        self._render(force=True)

    def _handle_wake_event(self, msg: String) -> None:
        del msg
        self._runtime.apply_wake_event(now_ms=now_ms(), duration_ms=800)
        self._render(force=True)

    def _handle_action_result(self, msg: String) -> None:
        envelope = ActionResultEnvelope.from_json(msg.data)
        if self._action_result_includes_display_command(envelope):
            self._render(force=True)
            return
        timestamp_ms = now_ms()
        if self._active_custom_face(timestamp_ms) is not None:
            self._render(force=True)
            return
        self._runtime.set_override(
            "happy" if envelope.ok else "error",
            now_ms=timestamp_ms,
            duration_ms=1200 if envelope.ok else 2000,
        )
        self._render(force=True)

    def _handle_display_command(self, msg: String) -> None:
        envelope = DisplayCommandEnvelope.from_json(msg.data)
        mode = envelope.mode.strip().lower()
        if mode == "custom":
            custom_face = normalize_custom_face_spec(envelope.face)
            if custom_face is None:
                self.get_logger().warning("display command ignored; invalid custom face spec")
                return
            timestamp_ms = envelope.created_at_ms or now_ms()
            self._custom_face = custom_face
            self._custom_face_until_ms = timestamp_ms + max(0, envelope.duration_ms)
            self._render(force=True)
            return

        expression = normalize_face_expression(envelope.expression)
        if expression is None:
            self.get_logger().warning(
                f"display command ignored; unsupported expression={envelope.expression!r}"
            )
            return
        self._custom_face = None
        self._custom_face_until_ms = 0
        self._runtime.set_override(
            expression,
            now_ms=envelope.created_at_ms or now_ms(),
            duration_ms=envelope.duration_ms,
        )
        self._render(force=True)

    def _tick(self) -> None:
        self._frame_index += 1
        self._runtime.tick(now_ms=now_ms())
        self._active_custom_face(now_ms())
        self._render(force=False)

    def _render(self, *, force: bool) -> None:
        custom_face = self._active_custom_face(now_ms())
        label = "custom" if custom_face is not None else self._runtime.expression
        key = (label, self._frame_index)
        if not force and self._last_rendered == key:
            return
        previous_expression = self._last_rendered[0] if self._last_rendered else None
        if custom_face is not None:
            self._display.show_custom_face(custom_face, frame_index=self._frame_index)
        else:
            self._display.show_expression(self._runtime.expression, frame_index=self._frame_index)
        self._last_rendered = key
        if previous_expression != label:
            self.get_logger().info(f"face expression changed to {label}")

    def _active_custom_face(self, timestamp_ms: int) -> CustomFaceSpec | None:
        if self._custom_face is None:
            return None
        if self._custom_face_until_ms > 0 and timestamp_ms > self._custom_face_until_ms:
            self._custom_face = None
            self._custom_face_until_ms = 0
            return None
        return self._custom_face

    def _action_result_includes_display_command(self, envelope: ActionResultEnvelope) -> bool:
        return any(receipt.name == "set_face_expression" for receipt in envelope.parsed_receipts())


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = ExpressionDisplayNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
