from __future__ import annotations

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..adapters.camera_adapter import PhoneRoiDetector, UsbCameraSnapshotAdapter
from ..adapters.distance_sensor_adapter import HcSr04DistanceAdapter, SimulatedDistanceAdapter
from ..core.config import EndpointConfig
from ..core.envelopes import FocusObservationEnvelope, now_ms
from ..core.topics import ASSISTANT_FOCUS_OBSERVATION_TOPIC


class FocusSensorNode(Node):
    def __init__(self) -> None:
        super().__init__("focus_sensor_node")
        self._config = EndpointConfig.from_env()
        self._publisher = self.create_publisher(String, ASSISTANT_FOCUS_OBSERVATION_TOPIC, 10)
        self._distance = self._build_distance_adapter()
        self._camera = UsbCameraSnapshotAdapter(
            camera_index=self._config.focus_camera_index,
            width=self._config.focus_camera_width,
            height=self._config.focus_camera_height,
            fps=self._config.focus_camera_fps,
            output_dir=f"{self._config.assistant_log_dir}/focus_snapshots",
            rotate_degrees=self._config.camera_rotate_degrees,
        )
        self._phone_detector = PhoneRoiDetector(
            roi=self._config.focus_phone_roi,
            edge_threshold=self._config.focus_phone_roi_edge_threshold,
        )
        self._last_snapshot_at_ms = 0
        self._timer = self.create_timer(
            self._config.focus_sensor_interval_ms / 1000.0,
            self._publish_observation,
        )
        self.get_logger().info(
            "focus_sensor_node started; "
            f"HC-SR04 trig=GPIO{self._config.focus_ultrasonic_trigger_gpio_pin} "
            f"echo=GPIO{self._config.focus_ultrasonic_echo_gpio_pin}, "
            f"camera_index={self._config.focus_camera_index}"
        )

    def destroy_node(self) -> bool:
        close = getattr(self._distance, "close", None)
        if callable(close):
            close()
        return super().destroy_node()

    def _build_distance_adapter(self):
        if not self._config.focus_enabled:
            return SimulatedDistanceAdapter()
        try:
            return HcSr04DistanceAdapter(
                trigger_pin=self._config.focus_ultrasonic_trigger_gpio_pin,
                echo_pin=self._config.focus_ultrasonic_echo_gpio_pin,
                max_distance_cm=max(200.0, self._config.focus_person_distance_cm * 2),
            )
        except Exception as exc:
            self.get_logger().warning(f"focus distance sensor unavailable, using simulation: {exc}")
            return SimulatedDistanceAdapter()

    def _publish_observation(self) -> None:
        created_at_ms = now_ms()
        distance_cm = self._distance.read_cm()
        person_present = distance_cm is not None and distance_cm <= self._config.focus_person_distance_cm
        frame = self._camera.capture_frame()
        phone_present, phone_confidence = self._phone_detector.detect(frame)
        snapshot_path = self._maybe_capture_snapshot(created_at_ms, person_present, phone_present)
        envelope = FocusObservationEnvelope(
            created_at_ms=created_at_ms,
            person_present=person_present,
            phone_present=phone_present,
            person_distance_cm=distance_cm,
            phone_distance_cm=None,
            snapshot_path=snapshot_path,
            confidence=min(1.0, (0.8 if distance_cm is not None else 0.0) * 0.5 + phone_confidence * 0.5),
        )
        self._publisher.publish(String(data=envelope.to_json()))

    def _maybe_capture_snapshot(
        self,
        created_at_ms: int,
        person_present: bool,
        phone_present: bool,
    ) -> str | None:
        interval_ms = self._config.focus_snapshot_interval_seconds * 1000
        if created_at_ms - self._last_snapshot_at_ms < interval_ms:
            return None
        if person_present and phone_present:
            return None
        self._last_snapshot_at_ms = created_at_ms
        reason = "away" if not person_present else "phone_missing"
        return self._camera.capture_snapshot(reason=reason)


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = FocusSensorNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
