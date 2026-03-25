from __future__ import annotations


RCLPY_IMPORT_ERROR: Exception | None = None

try:
    import rclpy
    from rclpy.node import Node
except ImportError as exc:  # pragma: no cover - exercised only outside ROS2 environments.
    rclpy = None
    Node = object  # type: ignore[assignment]
    RCLPY_IMPORT_ERROR = exc


def require_rclpy() -> None:
    if rclpy is None:
        raise RuntimeError(
            "rclpy is not available. Run this node inside the ros2_app container or a ROS2 shell."
        ) from RCLPY_IMPORT_ERROR
