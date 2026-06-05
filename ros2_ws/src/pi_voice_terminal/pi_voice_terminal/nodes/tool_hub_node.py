from __future__ import annotations

import json
from pathlib import Path
from time import monotonic

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..adapters.face_display_command_adapter import FaceDisplayCommandAdapter
from ..adapters.focus_adapter import FocusCommandAdapter
from ..adapters.servo_adapter import TrackingServoAdapter
from ..adapters.system_adapter import SystemControlAdapter
from ..boards.rpi4_voice_hat import Rpi4VoiceHatBoardProfile
from ..core.bridge_service import AssistantChatBridgeService
from ..core.capability_registry import default_capability_registry
from ..core.envelopes import (
    ActionResultEnvelope,
    DisplayCommandEnvelope,
    FocusCommandEnvelope,
    FocusStateEnvelope,
    TrackingCommandEnvelope,
    ToolCallEnvelope,
    now_ms,
)
from ..core.mcp import DeviceMcpServer
from ..core.skills import build_lazy_gpiozero_rgb_led
from ..core.tool_hub import ToolHub
from ..protocols.factory import build_remote_provider_connectors
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_DISPLAY_COMMAND_TOPIC,
    ASSISTANT_FOCUS_COMMAND_TOPIC,
    ASSISTANT_FOCUS_STATE_TOPIC,
    ASSISTANT_MCP_REQUEST_TOPIC,
    ASSISTANT_MCP_RESPONSE_TOPIC,
    ASSISTANT_QUERY_STATUS_SERVICE,
    ASSISTANT_TOOL_CALL_TOPIC,
    ASSISTANT_TRACKING_COMMAND_TOPIC,
)


class ToolHubNode(Node):
    def __init__(self) -> None:
        super().__init__("tool_hub_node")
        from ..core.config import EndpointConfig

        self._config = EndpointConfig.from_env()
        self._focus_command_publisher = self.create_publisher(
            String, ASSISTANT_FOCUS_COMMAND_TOPIC, 10
        )
        self._tracking_command_publisher = self.create_publisher(
            String, ASSISTANT_TRACKING_COMMAND_TOPIC, 10
        )
        self._display_command_publisher = self.create_publisher(
            String, ASSISTANT_DISPLAY_COMMAND_TOPIC, 10
        )
        self._focus_adapter = FocusCommandAdapter(self._publish_focus_command)
        self._servo_adapter = TrackingServoAdapter(self._publish_tracking_command)
        self._face_display_adapter = FaceDisplayCommandAdapter(self._publish_display_command)
        self._tool_hub = ToolHub(
            registry=default_capability_registry(),
            board_profile=Rpi4VoiceHatBoardProfile(
                volume_control_name=self._config.volume_control_name,
                led_red_gpio_pin=self._config.led_red_gpio_pin,
                led_green_gpio_pin=self._config.led_green_gpio_pin,
                led_blue_gpio_pin=self._config.led_blue_gpio_pin,
                led_default_color=self._config.led_default_color,
                led_active_high=self._config.led_active_high,
            ),
            adapters={
                "system": SystemControlAdapter(volume_control_name=self._config.volume_control_name),
                "gpio": build_lazy_gpiozero_rgb_led(
                    self._config.led_red_gpio_pin,
                    self._config.led_green_gpio_pin,
                    self._config.led_blue_gpio_pin,
                    self._config.led_active_high,
                ),
                "face_display": self._face_display_adapter,
                "servo": self._servo_adapter,
                "focus": self._focus_adapter,
            },
            allowed_permission_scopes=set(self._config.allowed_permission_scopes),
            audit_log_path=str(
                Path(self._config.assistant_log_dir) / "tool_hub_audit.jsonl"
            ),
        )
        self._chat_bridge_service: AssistantChatBridgeService | None = None
        if self._config.mcp_chat_enabled:
            try:
                self._chat_bridge_service = AssistantChatBridgeService(
                    self._config,
                    connectors=build_remote_provider_connectors(self._config),
                )
                self.get_logger().info("MCP assistant.chat bridge enabled")
            except Exception as exc:
                self.get_logger().warning(f"MCP assistant.chat bridge disabled: {exc}")
        self._mcp_server = DeviceMcpServer(
            tool_hub=self._tool_hub,
            server_name=self._config.assistant_device_name,
            server_version=self._config.assistant_device_version,
            chat_handler=self._handle_mcp_chat if self._chat_bridge_service is not None else None,
        )
        self._action_result_publisher = self.create_publisher(String, ASSISTANT_ACTION_RESULT_TOPIC, 10)
        self._mcp_response_publisher = self.create_publisher(String, ASSISTANT_MCP_RESPONSE_TOPIC, 10)
        self._tool_call_subscription = self.create_subscription(
            String, ASSISTANT_TOOL_CALL_TOPIC, self._handle_tool_call, 10
        )
        self._mcp_request_subscription = self.create_subscription(
            String, ASSISTANT_MCP_REQUEST_TOPIC, self._handle_mcp_request, 10
        )
        self._focus_state_subscription = self.create_subscription(
            String, ASSISTANT_FOCUS_STATE_TOPIC, self._handle_focus_state, 10
        )
        self._query_service = self.create_service(
            Trigger, ASSISTANT_QUERY_STATUS_SERVICE, self._handle_query_status
        )

    def destroy_node(self) -> bool:
        self._tool_hub.close()
        return super().destroy_node()

    def _handle_tool_call(self, msg: String) -> None:
        request = ToolCallEnvelope.from_json(msg.data)
        started = monotonic()
        receipts: list[dict[str, object]] = []
        ok = True
        for action in request.parsed_actions():
            try:
                receipt = self._tool_hub.execute_skill_action(
                    action,
                    session_id=request.session_id,
                )
                receipts.append(receipt.to_dict())
            except Exception as exc:
                ok = False
                receipts.append(
                    {
                        "ok": False,
                        "name": action.name,
                        "latency_ms": max(1, int((monotonic() - started) * 1000)),
                        "message": str(exc),
                    }
                )
        self._action_result_publisher.publish(
            String(
                data=ActionResultEnvelope(
                    session_id=request.session_id,
                    created_at_ms=now_ms(),
                    session_started_at_ms=request.session_started_at_ms,
                    latency_ms=int((monotonic() - started) * 1000),
                    receipts=receipts,
                    ok=ok,
                    error=None if ok else "one or more actions failed",
                    source=request.source,
                ).to_json()
            )
        )

    def _publish_focus_command(self, command: FocusCommandEnvelope) -> None:
        self._focus_command_publisher.publish(String(data=command.to_json()))

    def _publish_tracking_command(self, command: TrackingCommandEnvelope) -> None:
        self._tracking_command_publisher.publish(String(data=command.to_json()))

    def _publish_display_command(self, command: DisplayCommandEnvelope) -> None:
        self._display_command_publisher.publish(String(data=command.to_json()))

    def _handle_focus_state(self, msg: String) -> None:
        envelope = FocusStateEnvelope.from_json(msg.data)
        self._focus_adapter.update_status(
            {
                "focus_session_id": envelope.focus_session_id,
                "state": envelope.state,
                "target_minutes": envelope.target_minutes,
                "elapsed_seconds": envelope.elapsed_seconds,
                "effective_seconds": envelope.effective_seconds,
                "remaining_seconds": envelope.remaining_seconds,
                "person_present": envelope.person_present,
                "phone_present": envelope.phone_present,
                "away_count": envelope.away_count,
                "phone_missing_count": envelope.phone_missing_count,
                "last_snapshot_path": envelope.last_snapshot_path,
                "message": envelope.message,
            }
        )

    def _handle_mcp_request(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
            if not isinstance(payload, dict):
                raise ValueError("MCP request must be a JSON object")
            response_payload = self._mcp_server.handle_jsonrpc_payload(payload)
        except Exception as exc:
            response_payload = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": str(exc)},
            }
        self._mcp_response_publisher.publish(
            String(data=json.dumps(response_payload, ensure_ascii=False))
        )

    def _handle_mcp_chat(self, arguments: dict[str, object]) -> dict[str, object]:
        if self._chat_bridge_service is None:
            raise RuntimeError("assistant.chat bridge is not available")
        session_key = str(arguments.get("session_key", "")).strip()
        message = str(arguments.get("message", "")).strip()
        if not session_key:
            raise ValueError("assistant.chat requires session_key")
        if not message:
            raise ValueError("assistant.chat requires message")
        timeout_ms = int(arguments.get("timeout_ms", self._config.openclaw_chat_timeout_ms))
        idle_after_content_ms = int(
            arguments.get("idle_after_content_ms", self._config.openclaw_idle_after_content_ms)
        )
        result = self._chat_bridge_service.complete_chat(
            session_key=session_key,
            message=message,
            timeout_ms=max(1, timeout_ms),
            idle_after_content_ms=max(1, idle_after_content_ms),
        )
        return result.to_payload()

    def _handle_query_status(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        try:
            payload = self._tool_hub.get_device_status_payload()
            response.success = True
            response.message = json.dumps(payload, ensure_ascii=False)
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = ToolHubNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
