from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig


class OpenClawBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("openclaw_bridge_node")
        self._config = EndpointConfig.from_env()
        self.get_logger().info(f"OpenClaw WS endpoint set to {self._config.openclaw_ws_url}")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = OpenClawBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
