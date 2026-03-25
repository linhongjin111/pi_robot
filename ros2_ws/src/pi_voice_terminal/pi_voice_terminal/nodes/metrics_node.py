from __future__ import annotations

from time import monotonic

from ._ros import Node, rclpy, require_rclpy


class MetricsNode(Node):
    def __init__(self) -> None:
        super().__init__("metrics_node")
        self._started_at = monotonic()
        self._timer = self.create_timer(10.0, self._emit_health)
        self.get_logger().info("metrics_node initialized.")

    def _emit_health(self) -> None:
        uptime = monotonic() - self._started_at
        self.get_logger().info(f"metrics_heartbeat uptime_s={uptime:.1f}")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = MetricsNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
