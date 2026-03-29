from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.bridge_service import AssistantChatBridgeService
from ..core.config import EndpointConfig
from ..protocols.factory import build_remote_provider_connectors
from ..protocols.mqtt_connector import PahoMqttBridgeServer


class MqttBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("mqtt_bridge_node")
        self._config = EndpointConfig.from_env()
        self._bridge_server: PahoMqttBridgeServer | None = None
        if not self._config.mqtt_bridge_enabled:
            self.get_logger().info("MQTT bridge disabled by config")
            return
        if not self._config.mqtt_broker_host:
            self.get_logger().warning("MQTT bridge disabled: ASSISTANT_MQTT_BROKER_HOST is empty")
            return
        try:
            chat_service = AssistantChatBridgeService(
                self._config,
                connectors=build_remote_provider_connectors(self._config),
            )
            self._bridge_server = PahoMqttBridgeServer(
                host=self._config.mqtt_broker_host,
                port=self._config.mqtt_broker_port,
                request_topic=self._config.mqtt_request_topic,
                response_topic=self._config.mqtt_response_topic,
                username=self._config.mqtt_username,
                password=self._config.mqtt_password,
                keepalive_seconds=self._config.mqtt_keepalive_seconds,
                handler=lambda payload: self._handle_mqtt_request(chat_service, payload),
            )
            self.get_logger().info(
                "MQTT bridge listening on "
                f"{self._config.mqtt_broker_host}:{self._config.mqtt_broker_port} "
                f"topic={self._config.mqtt_request_topic}"
            )
        except Exception as exc:
            self.get_logger().error(f"Failed to start MQTT bridge: {exc}")

    def destroy_node(self) -> bool:
        if self._bridge_server is not None:
            self._bridge_server.close()
        return super().destroy_node()

    def _handle_mqtt_request(
        self,
        chat_service: AssistantChatBridgeService,
        payload: dict[str, object],
    ) -> dict[str, object]:
        request_id = payload.get("id")
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("MQTT chat request requires string id")
        if payload.get("type") != "assistant.chat":
            raise ValueError("Unsupported MQTT request type")
        session_key = str(payload.get("session_key", "")).strip()
        message = str(payload.get("message", "")).strip()
        if not session_key:
            raise ValueError("MQTT chat request requires session_key")
        if not message:
            raise ValueError("MQTT chat request requires message")
        result = chat_service.complete_chat(
            session_key=session_key,
            message=message,
            timeout_ms=int(payload.get("timeout_ms", self._config.openclaw_chat_timeout_ms)),
            idle_after_content_ms=int(
                payload.get("idle_after_content_ms", self._config.openclaw_idle_after_content_ms)
            ),
        )
        return {"id": request_id, "ok": True, "result": result.to_payload()}


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = MqttBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
