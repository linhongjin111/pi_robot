from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig


class AsrBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("asr_bridge_node")
        self._config = EndpointConfig.from_env()
        self.get_logger().info(f"whisper endpoint set to {self._config.whisper_base_url}")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = AsrBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
