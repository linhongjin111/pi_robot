from __future__ import annotations

from ._ros import Node, rclpy, require_rclpy


class AudioIONode(Node):
    def __init__(self) -> None:
        super().__init__("audio_io_node")
        self.get_logger().info("audio_io_node initialized; ALSA capture/playback wiring pending.")


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = AudioIONode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
