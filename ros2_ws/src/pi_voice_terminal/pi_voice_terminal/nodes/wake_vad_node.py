from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy


class WakeVadNode(Node):
    def __init__(self) -> None:
        super().__init__("wake_vad_node")
        self.get_logger().info("wake_vad_node initialized; VAD backend wiring pending.")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = WakeVadNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
