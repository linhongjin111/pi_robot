from __future__ import annotations

from pathlib import Path
from time import monotonic, sleep

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..adapters.camera_adapter import apply_camera_rotation
from ..core.config import EndpointConfig
from ..core.envelopes import TrackingCommandEnvelope, TrackingStateEnvelope, now_ms
from ..core.topics import ASSISTANT_TRACKING_COMMAND_TOPIC, ASSISTANT_TRACKING_STATE_TOPIC
from ..core.tracking import (
    DetectionBox,
    ServoTracker,
    ServoTrackingConfig,
    SmoothedDetectionTracker,
    parse_tflite_detection_outputs,
)


class _NoopServo:
    angle: float | None = None

    def detach(self) -> None:
        self.angle = None

    def close(self) -> None:
        self.detach()


class PanTiltServoRig:
    def __init__(
        self,
        *,
        pan_pin: int,
        tilt_pin: int,
        use_pigpio: bool,
        logger,
    ) -> None:
        self._logger = logger
        self._attached = False
        try:
            from gpiozero import AngularServo, Device  # type: ignore[import-not-found]

            if use_pigpio:
                try:
                    from gpiozero.pins.pigpio import PiGPIOFactory  # type: ignore[import-not-found]

                    Device.pin_factory = PiGPIOFactory()
                except Exception as exc:
                    logger.warning(f"pigpio unavailable, using gpiozero default pin factory: {exc}")
            servo_kwargs = {
                "min_angle": -90,
                "max_angle": 90,
                "initial_angle": None,
                "min_pulse_width": 0.0005,
                "max_pulse_width": 0.0025,
            }
            self._pan = AngularServo(pan_pin, **servo_kwargs)
            self._tilt = AngularServo(tilt_pin, **servo_kwargs)
        except Exception as exc:
            logger.warning(f"pan/tilt servos unavailable, using simulation: {exc}")
            self._pan = _NoopServo()
            self._tilt = _NoopServo()

    @property
    def attached(self) -> bool:
        return self._attached

    def set_angles(self, *, pan_angle: float, tilt_angle: float) -> None:
        self._pan.angle = pan_angle
        self._tilt.angle = tilt_angle
        self._attached = True

    def detach(self) -> None:
        for servo in (self._pan, self._tilt):
            detach = getattr(servo, "detach", None)
            if callable(detach):
                detach()
        self._attached = False

    def close(self) -> None:
        self.detach()
        for servo in (self._pan, self._tilt):
            close = getattr(servo, "close", None)
            if callable(close):
                close()


class PersonFaceDetector:
    def __init__(
        self,
        *,
        model_path: str,
        labels_path: str,
        face_model_path: str,
        threshold: float,
        min_area_ratio: float,
        logger,
    ) -> None:
        self._threshold = threshold
        self._min_area_ratio = min_area_ratio
        self._logger = logger
        self._interpreter = None
        self._input_details = None
        self._output_details = None
        self._labels = self._load_labels(labels_path)
        self._face_detector = None
        self._face_cascade = None
        self._load_tflite(model_path)
        self._load_yunet_face_detector(face_model_path)
        self._load_face_fallback()

    def detect(self, frame, target_label: str) -> DetectionBox | None:
        if target_label == "face":
            detection = self._detect_face_yunet(frame)
            if detection is not None:
                return detection
        detection = self._detect_tflite(frame, target_label)
        if detection is not None:
            return detection
        if target_label in {"person", "face"}:
            return self._detect_face(frame)
        return None

    def _load_tflite(self, model_path: str) -> None:
        path = Path(model_path).expanduser()
        if not path.exists():
            self._logger.warning(f"TFLite model not found, face fallback only: {path}")
            return
        try:
            try:
                import tflite_runtime.interpreter as tflite  # type: ignore[import-not-found]
            except ImportError:
                try:
                    import tensorflow as tf  # type: ignore[import-not-found]

                    tflite = tf.lite
                except ImportError:
                    from ai_edge_litert import interpreter as tflite  # type: ignore[import-not-found]
            self._interpreter = tflite.Interpreter(model_path=str(path))
            self._interpreter.allocate_tensors()
            self._input_details = self._interpreter.get_input_details()
            self._output_details = self._interpreter.get_output_details()
        except Exception as exc:
            self._logger.warning(f"TFLite detector unavailable, face fallback only: {exc}")
            self._interpreter = None

    def _load_yunet_face_detector(self, face_model_path: str) -> None:
        path = Path(face_model_path).expanduser()
        if not path.exists():
            self._logger.warning(f"YuNet face model not found, Haar face fallback only: {path}")
            return
        try:
            import cv2  # type: ignore[import-not-found]

            factory = getattr(cv2, "FaceDetectorYN_create", None)
            if factory is None:
                self._logger.warning("OpenCV FaceDetectorYN unavailable, Haar face fallback only.")
                return
            self._face_detector = factory(
                str(path),
                "",
                (320, 320),
                self._threshold,
                0.3,
                5000,
            )
        except Exception as exc:
            self._logger.warning(f"YuNet face detector unavailable, Haar face fallback only: {exc}")
            self._face_detector = None

    def _load_face_fallback(self) -> None:
        try:
            import cv2  # type: ignore[import-not-found]

            cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
            self._face_cascade = cv2.CascadeClassifier(cascade_path)
            if self._face_cascade.empty():
                self._face_cascade = None
        except Exception:
            self._face_cascade = None

    def _load_labels(self, labels_path: str) -> dict[int, str]:
        path = Path(labels_path).expanduser()
        if not path.exists():
            return {}
        labels: dict[int, str] = {}
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            normalized = line.strip()
            if not normalized:
                continue
            parts = normalized.split(maxsplit=1)
            if len(parts) == 2 and parts[0].isdigit():
                labels[int(parts[0])] = parts[1].strip()
            else:
                labels[index] = normalized
        return labels

    def _detect_tflite(self, frame, target_label: str) -> DetectionBox | None:
        if self._interpreter is None or self._input_details is None or self._output_details is None:
            return None
        try:
            import cv2  # type: ignore[import-not-found]
            import numpy as np

            input_detail = self._input_details[0]
            _, input_height, input_width, _ = input_detail["shape"]
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (int(input_width), int(input_height)))
            tensor = np.expand_dims(resized, axis=0)
            if input_detail["dtype"] != tensor.dtype:
                tensor = tensor.astype(input_detail["dtype"])
            self._interpreter.set_tensor(input_detail["index"], tensor)
            self._interpreter.invoke()
            outputs = [
                self._interpreter.get_tensor(detail["index"])
                for detail in self._output_details
            ]
            return self._parse_tflite_outputs(outputs, target_label)
        except Exception as exc:
            self._logger.warning(f"TFLite detection failed, using fallback next frame: {exc}")
            return None

    def _parse_tflite_outputs(
        self,
        outputs: list[object],
        target_label: str,
    ) -> DetectionBox | None:
        return parse_tflite_detection_outputs(
            outputs,
            labels=self._labels,
            target_label=target_label,
            threshold=self._threshold,
            min_area_ratio=self._min_area_ratio,
        )

    def _detect_face_yunet(self, frame) -> DetectionBox | None:
        if self._face_detector is None:
            return None
        try:
            height, width = frame.shape[:2]
            self._face_detector.setInputSize((int(width), int(height)))
            _, faces = self._face_detector.detect(frame)
            if faces is None or len(faces) == 0:
                return None
            detections: list[DetectionBox] = []
            for face in faces:
                x, y, w, h = [float(item) for item in face[:4]]
                score = float(face[-1])
                if score < self._threshold:
                    continue
                detection = DetectionBox(
                    label="face",
                    score=score,
                    xmin=max(0.0, x / width),
                    ymin=max(0.0, y / height),
                    xmax=min(1.0, (x + w) / width),
                    ymax=min(1.0, (y + h) / height),
                )
                if detection.area_ratio >= self._min_area_ratio:
                    detections.append(detection)
            if not detections:
                return None
            return max(detections, key=lambda item: (item.area_ratio, item.score))
        except Exception:
            return None

    def _detect_face(self, frame) -> DetectionBox | None:
        if self._face_cascade is None:
            return None
        try:
            import cv2  # type: ignore[import-not-found]

            height, width = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = self._face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5)
            if len(faces) == 0:
                return None
            x, y, w, h = max(faces, key=lambda item: item[2] * item[3])
            detection = DetectionBox(
                label="face",
                score=0.6,
                xmin=x / width,
                ymin=y / height,
                xmax=(x + w) / width,
                ymax=(y + h) / height,
            )
            return detection if detection.area_ratio >= self._min_area_ratio else None
        except Exception:
            return None


class VisionTrackingNode(Node):
    def __init__(self) -> None:
        super().__init__("vision_tracking_node")
        self._config = EndpointConfig.from_env()
        tracking_config = ServoTrackingConfig(
            frame_width=self._config.focus_camera_width,
            frame_height=self._config.focus_camera_height,
            pan_initial_angle=self._config.tracking_pan_initial_angle,
            tilt_initial_angle=self._config.tracking_tilt_initial_angle,
            pan_kp=self._config.tracking_pan_kp,
            tilt_kp=self._config.tracking_tilt_kp,
            pan_deadband_px=self._config.tracking_pan_deadband_px,
            tilt_deadband_px=self._config.tracking_tilt_deadband_px,
            pan_max_step=self._config.tracking_pan_max_step,
            tilt_max_step=self._config.tracking_tilt_max_step,
            stable_deadband_px=self._config.tracking_stable_deadband_px,
            stable_min_frames=self._config.tracking_stable_min_frames,
            min_target_area_ratio=self._config.tracking_min_target_area_ratio,
        )
        self._tracker = ServoTracker(tracking_config)
        self._detection_smoother = SmoothedDetectionTracker(history_size=5, hold_frames=3)
        self._servo_rig = PanTiltServoRig(
            pan_pin=self._config.tracking_pan_gpio_pin,
            tilt_pin=self._config.tracking_tilt_gpio_pin,
            use_pigpio=self._config.tracking_use_pigpio,
            logger=self.get_logger(),
        )
        self._detector = PersonFaceDetector(
            model_path=self._config.tracking_model_path,
            labels_path=self._config.tracking_labels_path,
            face_model_path=self._config.tracking_face_model_path,
            threshold=self._config.tracking_detection_threshold,
            min_area_ratio=self._config.tracking_min_target_area_ratio,
            logger=self.get_logger(),
        )
        self._cap = None
        self._enabled = False
        self._target_label = "face"
        self._stable_target_frames = 0
        self._missed_frames = 0
        self._last_seen_at_ms: int | None = None
        self._last_detection_label: str | None = None
        self._error: str | None = None
        self._publisher = self.create_publisher(String, ASSISTANT_TRACKING_STATE_TOPIC, 10)
        self._subscription = self.create_subscription(
            String,
            ASSISTANT_TRACKING_COMMAND_TOPIC,
            self._handle_command,
            10,
        )
        self._timer = self.create_timer(1.0 / max(1, self._config.tracking_update_hz), self._tick)
        self.get_logger().info(
            "vision_tracking_node started; "
            f"camera_index={self._config.focus_camera_index}, "
            f"pan=GPIO{self._config.tracking_pan_gpio_pin}, "
            f"tilt=GPIO{self._config.tracking_tilt_gpio_pin}"
        )

    def destroy_node(self) -> bool:
        self._close_camera()
        self._servo_rig.close()
        return super().destroy_node()

    def _handle_command(self, msg: String) -> None:
        command = TrackingCommandEnvelope.from_json(msg.data)
        normalized = command.command.strip().lower()
        if normalized in {"start", "resume"}:
            self._target_label = (command.target_label or "face").strip().lower() or "face"
            self._enabled = True
            self._error = None
            self._detection_smoother.reset()
            self._open_camera()
        elif normalized == "wave":
            self._wave_servos(count=command.count)
        elif normalized == "shake":
            self._shake_servos(count=command.count)
        elif normalized == "nod":
            self._nod_servos(count=command.count)
        elif normalized in {"pause", "stop"}:
            self._enabled = False
            self._stable_target_frames = 0
            self._missed_frames = 0
            self._last_detection_label = None
            self._detection_smoother.reset()
            self._servo_rig.detach()
            if normalized == "stop":
                self._close_camera()
        self._publish_state("tracking command handled")

    def _wave_servos(self, *, count: int) -> None:
        cycles = max(1, min(3, int(count)))
        original_pan = self._tracker.pan_angle
        original_tilt = self._tracker.tilt_angle
        left_pan = max(self._tracker.config.pan_min_angle, original_pan - 18.0)
        right_pan = min(self._tracker.config.pan_max_angle, original_pan + 18.0)
        nod_tilt = max(self._tracker.config.tilt_min_angle, original_tilt - 8.0)

        try:
            for _ in range(cycles):
                self._servo_rig.set_angles(pan_angle=left_pan, tilt_angle=original_tilt)
                sleep(0.18)
                self._servo_rig.set_angles(pan_angle=right_pan, tilt_angle=original_tilt)
                sleep(0.18)
                self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=nod_tilt)
                sleep(0.14)
                self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=original_tilt)
                sleep(0.14)
            self._tracker.pan_angle = original_pan
            self._tracker.tilt_angle = original_tilt
            self._error = None
            self._publish_state(f"servo wave completed x{cycles}")
        except Exception as exc:
            self._error = str(exc)
            self._publish_state("servo wave failed")

    def _shake_servos(self, *, count: int) -> None:
        cycles = max(1, min(3, int(count)))
        original_pan = self._tracker.pan_angle
        original_tilt = self._tracker.tilt_angle
        left_pan = max(self._tracker.config.pan_min_angle, original_pan - 18.0)
        right_pan = min(self._tracker.config.pan_max_angle, original_pan + 18.0)

        try:
            for _ in range(cycles):
                self._servo_rig.set_angles(pan_angle=left_pan, tilt_angle=original_tilt)
                sleep(0.18)
                self._servo_rig.set_angles(pan_angle=right_pan, tilt_angle=original_tilt)
                sleep(0.18)
            self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=original_tilt)
            self._tracker.pan_angle = original_pan
            self._tracker.tilt_angle = original_tilt
            self._error = None
            self._publish_state(f"servo shake completed x{cycles}")
        except Exception as exc:
            self._error = str(exc)
            self._publish_state("servo shake failed")

    def _nod_servos(self, *, count: int) -> None:
        cycles = max(1, min(3, int(count)))
        original_pan = self._tracker.pan_angle
        original_tilt = self._tracker.tilt_angle
        down_tilt = max(self._tracker.config.tilt_min_angle, original_tilt - 18.0)
        up_tilt = min(self._tracker.config.tilt_max_angle, original_tilt + 12.0)

        try:
            for _ in range(cycles):
                self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=down_tilt)
                sleep(0.16)
                self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=up_tilt)
                sleep(0.16)
            self._servo_rig.set_angles(pan_angle=original_pan, tilt_angle=original_tilt)
            self._tracker.pan_angle = original_pan
            self._tracker.tilt_angle = original_tilt
            self._error = None
            self._publish_state(f"servo nod completed x{cycles}")
        except Exception as exc:
            self._error = str(exc)
            self._publish_state("servo nod failed")

    def _tick(self) -> None:
        if not self._enabled:
            self._publish_state("tracking idle")
            return
        if self._cap is None:
            self._open_camera()
        if self._cap is None:
            self._missed_frames += 1
            self._publish_state("camera unavailable")
            return
        start = monotonic()
        ok, frame = self._cap.read()
        if not ok or frame is None:
            self._missed_frames += 1
            self._publish_state("frame unavailable")
            return
        frame = apply_camera_rotation(frame, self._config.camera_rotate_degrees)

        raw_detection = self._detector.detect(frame, self._target_label)
        detection = self._detection_smoother.update(raw_detection)
        update = self._tracker.update(detection)
        if detection is None:
            self._stable_target_frames = 0
            self._missed_frames += 1
            self._last_detection_label = None
        else:
            self._missed_frames = 0
            self._last_seen_at_ms = now_ms()
            self._last_detection_label = detection.label
            self._stable_target_frames = self._stable_target_frames + 1 if update.stable else 0
            self._servo_rig.set_angles(
                pan_angle=update.pan_angle,
                tilt_angle=update.tilt_angle,
            )
        latency_ms = int((monotonic() - start) * 1000)
        self._publish_state(f"tracking latency {latency_ms}ms")

    def _open_camera(self) -> None:
        if self._cap is not None:
            return
        try:
            import cv2  # type: ignore[import-not-found]

            cap = cv2.VideoCapture(self._config.focus_camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._config.focus_camera_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._config.focus_camera_height)
            cap.set(cv2.CAP_PROP_FPS, self._config.focus_camera_fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not cap.isOpened():
                cap.release()
                raise RuntimeError(f"cannot open camera index {self._config.focus_camera_index}")
            self._cap = cap
        except Exception as exc:
            self._error = str(exc)
            self._cap = None

    def _close_camera(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def _publish_state(self, message: str) -> None:
        envelope = TrackingStateEnvelope(
            created_at_ms=now_ms(),
            enabled=self._config.focus_enabled,
            tracking_active=self._enabled,
            target_label=self._target_label,
            pan_angle=self._tracker.pan_angle,
            tilt_angle=self._tracker.tilt_angle,
            stable_target_frames=self._stable_target_frames,
            missed_frames=self._missed_frames,
            servos_attached=self._servo_rig.attached,
            last_detection_label=self._last_detection_label,
            last_seen_at_ms=self._last_seen_at_ms,
            error=self._error,
            message=message,
        )
        self._publisher.publish(String(data=envelope.to_json()))


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = VisionTrackingNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
