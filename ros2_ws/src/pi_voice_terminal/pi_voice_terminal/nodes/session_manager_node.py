from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy
from ..core.state_machine import SessionStateMachine


class SessionManagerNode(Node):
    def __init__(self) -> None:
        super().__init__("session_manager_node")
        self._machine = SessionStateMachine()
        self._timer = self.create_timer(5.0, self._emit_debug_state)
        self.get_logger().info(f"session_manager_node started in state {self._machine.state.value}")

    def _emit_debug_state(self) -> None:
        self.get_logger().debug(
            f"active_state={self._machine.state.value} session_id={self._machine.session_id}"
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = SessionManagerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
