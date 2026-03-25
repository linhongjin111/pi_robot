from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.skills import DryRunActionExecutor


class ActionExecutorNode(Node):
    def __init__(self) -> None:
        super().__init__("action_executor_node")
        self._executor = DryRunActionExecutor()
        self.get_logger().info("action_executor_node started with whitelist-only dry-run executor.")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = ActionExecutorNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
