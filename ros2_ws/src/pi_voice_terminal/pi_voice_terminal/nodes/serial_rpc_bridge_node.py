from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.bridge_service import AssistantChatBridgeService
from ..core.config import EndpointConfig
from ..protocols.factory import build_remote_provider_connectors
from ..protocols.serial_rpc_connector import SerialRpcBridgeServer


class SerialRpcBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("serial_rpc_bridge_node")
        self._config = EndpointConfig.from_env()
        self._bridge_server: SerialRpcBridgeServer | None = None
        if not self._config.serial_rpc_bridge_enabled:
            self.get_logger().info("Serial RPC bridge disabled by config")
            return
        if not self._config.serial_rpc_port:
            self.get_logger().warning("Serial RPC bridge disabled: ASSISTANT_SERIAL_RPC_PORT is empty")
            return
        try:
            chat_service = AssistantChatBridgeService(
                self._config,
                connectors=build_remote_provider_connectors(self._config),
            )
            self._bridge_server = SerialRpcBridgeServer(
                port=self._config.serial_rpc_port,
                baudrate=self._config.serial_rpc_baudrate,
                read_timeout_ms=self._config.serial_rpc_read_timeout_ms,
                handler=lambda request: self._handle_serial_request(chat_service, request),
            )
            self.get_logger().info(
                "Serial RPC bridge listening on "
                f"{self._config.serial_rpc_port}@{self._config.serial_rpc_baudrate}"
            )
        except Exception as exc:
            self.get_logger().error(f"Failed to start serial RPC bridge: {exc}")

    def destroy_node(self) -> bool:
        if self._bridge_server is not None:
            self._bridge_server.close()
        return super().destroy_node()

    def _handle_serial_request(
        self,
        chat_service: AssistantChatBridgeService,
        request: dict[str, object],
    ) -> dict[str, object]:
        request_id = request.get("id")
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("Serial RPC request requires string id")
        method = str(request.get("method", "")).strip()
        params = request.get("params")
        if not isinstance(params, dict):
            params = {}
        if method == "session.hello":
            return {
                "id": request_id,
                "ok": True,
                "protocol": "assistant.serial.rpc.v1",
            }
        if method != "chat.send":
            raise ValueError(f"Unsupported serial RPC method: {method}")
        session_key = str(params.get("session_key", "")).strip()
        message = str(params.get("message", "")).strip()
        if not session_key:
            raise ValueError("Serial RPC chat.send requires session_key")
        if not message:
            raise ValueError("Serial RPC chat.send requires message")
        result = chat_service.complete_chat(
            session_key=session_key,
            message=message,
            timeout_ms=int(params.get("timeout_ms", self._config.openclaw_chat_timeout_ms)),
            idle_after_content_ms=int(
                params.get("idle_after_content_ms", self._config.openclaw_idle_after_content_ms)
            ),
        )
        return {"id": request_id, "ok": True, "result": result.to_payload()}


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = SerialRpcBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
