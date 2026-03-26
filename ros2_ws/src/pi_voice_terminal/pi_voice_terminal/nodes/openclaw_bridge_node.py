from __future__ import annotations

from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import (
    OpenClawGatewayClient,
    build_openclaw_chat_request,
    sanitize_spoken_reply_text,
)
from ..core.config import EndpointConfig
from ..core.envelopes import AsrTextEnvelope, DialogReplyEnvelope, now_ms
from ..core.topics import ASSISTANT_ASR_TEXT_TOPIC, ASSISTANT_DIALOG_REPLY_TOPIC


class OpenClawBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("openclaw_bridge_node")
        self._config = EndpointConfig.from_env()
        self._client = OpenClawGatewayClient(
            self._config.openclaw_ws_url,
            token=self._config.openclaw_token,
            state_dir=self._config.openclaw_client_state_dir,
            idle_after_content_ms=self._config.openclaw_idle_after_content_ms,
        )
        self._publisher = self.create_publisher(String, ASSISTANT_DIALOG_REPLY_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_ASR_TEXT_TOPIC, self._handle_asr_text, 10
        )
        self.get_logger().info(
            "OpenClaw WS endpoint set to "
            f"{self._config.openclaw_ws_url}; "
            f"timeout_ms={self._config.openclaw_chat_timeout_ms} "
            f"idle_after_content_ms={self._config.openclaw_idle_after_content_ms}"
        )

    def _handle_asr_text(self, msg: String) -> None:
        asr = AsrTextEnvelope.from_json(msg.data)
        if not asr.text.strip():
            fallback = DialogReplyEnvelope(
                session_id=asr.session_id,
                reply_text="没听清，请再说一遍。",
                created_at_ms=now_ms(),
                session_started_at_ms=asr.session_started_at_ms,
                latency_ms=0,
                error=asr.error or "empty transcription",
            )
            self._publisher.publish(String(data=fallback.to_json()))
            return

        started = monotonic()
        try:
            gateway_request = build_openclaw_chat_request(asr.text)
            result = self._client.send_chat(
                session_key=f"assistant:{asr.session_id}",
                message=gateway_request.message or asr.text,
                timeout_ms=self._config.openclaw_chat_timeout_ms,
                idle_after_content_ms=gateway_request.idle_after_content_ms,
            )
            spoken_reply = sanitize_spoken_reply_text(result.reply_text)
            if spoken_reply != result.reply_text.strip():
                self.get_logger().info(
                    "sanitized dialog reply for TTS; "
                    f"raw_chars={len(result.reply_text.strip())} spoken_chars={len(spoken_reply)}"
                )
            envelope = DialogReplyEnvelope(
                session_id=asr.session_id,
                reply_text=spoken_reply or "好的。",
                created_at_ms=now_ms(),
                session_started_at_ms=asr.session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                actions=[
                    {"name": action.name, "arguments": action.arguments} for action in result.actions
                ],
                run_id=result.run_id,
            )
        except Exception as exc:
            self.get_logger().error(f"OpenClaw request failed: {exc}")
            envelope = DialogReplyEnvelope(
                session_id=asr.session_id,
                reply_text="网络暂时不可用，请稍后再试。",
                created_at_ms=now_ms(),
                session_started_at_ms=asr.session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                error=str(exc),
            )

        self._publisher.publish(String(data=envelope.to_json()))


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = OpenClawBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
