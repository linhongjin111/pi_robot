from __future__ import annotations

from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig
from ..core.envelopes import ActionResultEnvelope, DialogReplyEnvelope, TtsRequestEnvelope, now_ms
from ..core.skills import LocalActionExecutor
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
)


class ActionExecutorNode(Node):
    def __init__(self) -> None:
        super().__init__("action_executor_node")
        self._config = EndpointConfig.from_env()
        self._executor = LocalActionExecutor(
            volume_control_name=self._config.volume_control_name,
            led_red_gpio_pin=self._config.led_red_gpio_pin,
            led_green_gpio_pin=self._config.led_green_gpio_pin,
            led_blue_gpio_pin=self._config.led_blue_gpio_pin,
            led_default_color=self._config.led_default_color,
            led_active_high=self._config.led_active_high,
        )
        self._action_result_publisher = self.create_publisher(String, ASSISTANT_ACTION_RESULT_TOPIC, 10)
        self._tts_request_publisher = self.create_publisher(String, ASSISTANT_TTS_TEXT_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_REPLY_TOPIC, self._handle_dialog_reply, 10
        )
        self.get_logger().info(
            "action_executor_node started with local executor; "
            f"volume_control={self._config.volume_control_name}, "
            "led_rgb_pins="
            f"{self._config.led_red_gpio_pin}/"
            f"{self._config.led_green_gpio_pin}/"
            f"{self._config.led_blue_gpio_pin}, "
            f"led_default_color={self._config.led_default_color}, "
            f"led_active_high={self._config.led_active_high}"
        )

    def shutdown(self) -> None:
        self._executor.close()

    def _handle_dialog_reply(self, msg: String) -> None:
        dialog = DialogReplyEnvelope.from_json(msg.data)
        reply = dialog.to_dialog_reply()
        started = monotonic()
        receipts = []
        ok = True

        for action in reply.actions:
            try:
                receipt = self._executor.execute(action)
            except Exception as exc:
                ok = False
                receipt = {
                    "ok": False,
                    "name": action.name,
                    "latency_ms": int((monotonic() - started) * 1000),
                    "message": str(exc),
                }
            else:
                receipt = receipt.to_dict()
            receipts.append(receipt)

        if reply.actions:
            self._action_result_publisher.publish(
                String(
                    data=ActionResultEnvelope(
                        session_id=dialog.session_id,
                        created_at_ms=now_ms(),
                        session_started_at_ms=dialog.session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        receipts=receipts,
                        ok=ok,
                        error=None if ok else "one or more actions failed",
                    ).to_json()
                )
            )

        spoken_reply = dialog.reply_text if ok else "执行失败，请检查设备状态。"
        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=dialog.session_id,
                    text=spoken_reply,
                    created_at_ms=now_ms(),
                    session_started_at_ms=dialog.session_started_at_ms,
                ).to_json()
            )
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = ActionExecutorNode()
    try:
        rclpy.spin(node)
    finally:
        node.shutdown()
        node.destroy_node()
        rclpy.shutdown()
