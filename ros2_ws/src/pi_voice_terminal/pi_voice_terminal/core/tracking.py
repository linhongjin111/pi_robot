from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .envelopes import TrackingStateEnvelope


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


@dataclass(frozen=True)
class DetectionBox:
    label: str
    score: float
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    @property
    def center_x(self) -> float:
        return (self.xmin + self.xmax) * 0.5

    @property
    def center_y(self) -> float:
        return (self.ymin + self.ymax) * 0.5

    @property
    def area_ratio(self) -> float:
        return max(0.0, (self.xmax - self.xmin) * (self.ymax - self.ymin))


class SmoothedDetectionTracker:
    def __init__(
        self,
        *,
        history_size: int = 5,
        hold_frames: int = 3,
        max_center_jump: float = 0.35,
    ) -> None:
        self._history_size = max(1, int(history_size))
        self._hold_frames = max(0, int(hold_frames))
        self._max_center_jump = max(0.0, float(max_center_jump))
        self._history: list[DetectionBox] = []
        self._missed_frames = 0

    def reset(self) -> None:
        self._history.clear()
        self._missed_frames = 0

    def update(self, detection: DetectionBox | None) -> DetectionBox | None:
        if detection is None:
            self._missed_frames += 1
            if self._history and self._missed_frames <= self._hold_frames:
                return self._weighted_average(self._history)
            self.reset()
            return None

        self._missed_frames = 0
        if self._history and self._is_large_jump(detection, self._history[-1]):
            self._history = [detection]
            return detection

        self._history.append(detection)
        if len(self._history) > self._history_size:
            self._history = self._history[-self._history_size :]
        return self._weighted_average(self._history)

    def _is_large_jump(self, detection: DetectionBox, previous: DetectionBox) -> bool:
        center_jump = max(
            abs(detection.center_x - previous.center_x),
            abs(detection.center_y - previous.center_y),
        )
        return center_jump > self._max_center_jump

    @staticmethod
    def _weighted_average(detections: list[DetectionBox]) -> DetectionBox:
        total_weight = sum(max(0.01, item.score) for item in detections)
        if total_weight <= 0:
            return detections[-1]
        return DetectionBox(
            label=detections[-1].label,
            score=max(item.score for item in detections),
            xmin=sum(item.xmin * max(0.01, item.score) for item in detections) / total_weight,
            ymin=sum(item.ymin * max(0.01, item.score) for item in detections) / total_weight,
            xmax=sum(item.xmax * max(0.01, item.score) for item in detections) / total_weight,
            ymax=sum(item.ymax * max(0.01, item.score) for item in detections) / total_weight,
        )


def parse_tflite_detection_outputs(
    outputs: list[object],
    *,
    labels: dict[int, str],
    target_label: str,
    threshold: float,
    min_area_ratio: float,
) -> DetectionBox | None:
    boxes = classes = scores = None
    if len(outputs) >= 3:
        # The lab07 SSD model exposes outputs in this order:
        # boxes, class ids, scores, count. Person is class id 0, so
        # numeric range guessing would incorrectly treat classes as scores.
        boxes = outputs[0][0]
        classes = outputs[1][0]
        scores = outputs[2][0]
    else:
        for output in outputs:
            shape = getattr(output, "shape", ())
            if len(shape) == 3 and shape[-1] == 4:
                boxes = output[0]
            elif len(shape) >= 2:
                values = output[0]
                if len(values) == 0:
                    continue
                max_value = float(max(values))
                if max_value <= 1.0 and scores is None:
                    scores = values
                elif classes is None:
                    classes = values
    if boxes is None or classes is None or scores is None:
        return None

    best: DetectionBox | None = None
    for box, raw_class, raw_score in zip(boxes, classes, scores, strict=False):
        label = labels.get(int(raw_class), str(int(raw_class)))
        score = float(raw_score)
        if label != target_label or score < threshold:
            continue
        ymin, xmin, ymax, xmax = [float(item) for item in box]
        detection = DetectionBox(label=label, score=score, xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax)
        if detection.area_ratio < min_area_ratio:
            continue
        if best is None or detection.score > best.score:
            best = detection
    return best


@dataclass(frozen=True)
class ServoTrackingConfig:
    frame_width: int = 640
    frame_height: int = 480
    pan_initial_angle: float = 0.0
    tilt_initial_angle: float = -80.0
    pan_min_angle: float = -90.0
    pan_max_angle: float = 90.0
    tilt_min_angle: float = -90.0
    tilt_max_angle: float = 90.0
    pan_kp: float = -10.0
    tilt_kp: float = -10.0
    pan_deadband_px: float = 55.0
    tilt_deadband_px: float = 45.0
    pan_max_step: float = 1.0
    tilt_max_step: float = 1.0
    stable_deadband_px: float = 70.0
    stable_min_frames: int = 3
    min_target_area_ratio: float = 0.015


@dataclass(frozen=True)
class ServoTrackingUpdate:
    pan_angle: float
    tilt_angle: float
    pan_delta: float
    tilt_delta: float
    stable: bool
    target_found: bool
    error_x_px: float = 0.0
    error_y_px: float = 0.0


class ServoTracker:
    def __init__(self, config: ServoTrackingConfig) -> None:
        self.config = config
        self.pan_angle = clamp(
            config.pan_initial_angle,
            config.pan_min_angle,
            config.pan_max_angle,
        )
        self.tilt_angle = clamp(
            config.tilt_initial_angle,
            config.tilt_min_angle,
            config.tilt_max_angle,
        )

    def update(self, detection: DetectionBox | None) -> ServoTrackingUpdate:
        if detection is None:
            return ServoTrackingUpdate(
                pan_angle=self.pan_angle,
                tilt_angle=self.tilt_angle,
                pan_delta=0.0,
                tilt_delta=0.0,
                stable=False,
                target_found=False,
            )

        width = max(1, self.config.frame_width)
        height = max(1, self.config.frame_height)
        error_x = detection.center_x * width - width * 0.5
        error_y = detection.center_y * height - height * 0.5
        pan_delta = self._axis_delta(
            error=error_x,
            frame_span=width,
            deadband=self.config.pan_deadband_px,
            gain=self.config.pan_kp,
            max_step=self.config.pan_max_step,
        )
        tilt_delta = self._axis_delta(
            error=error_y,
            frame_span=height,
            deadband=self.config.tilt_deadband_px,
            gain=self.config.tilt_kp,
            max_step=self.config.tilt_max_step,
        )
        self.pan_angle = clamp(
            self.pan_angle + pan_delta,
            self.config.pan_min_angle,
            self.config.pan_max_angle,
        )
        self.tilt_angle = clamp(
            self.tilt_angle + tilt_delta,
            self.config.tilt_min_angle,
            self.config.tilt_max_angle,
        )
        stable = (
            abs(error_x) <= self.config.stable_deadband_px
            and abs(error_y) <= self.config.stable_deadband_px
        )
        return ServoTrackingUpdate(
            pan_angle=self.pan_angle,
            tilt_angle=self.tilt_angle,
            pan_delta=pan_delta,
            tilt_delta=tilt_delta,
            stable=stable,
            target_found=True,
            error_x_px=error_x,
            error_y_px=error_y,
        )

    @staticmethod
    def _axis_delta(
        *,
        error: float,
        frame_span: int,
        deadband: float,
        gain: float,
        max_step: float,
    ) -> float:
        if abs(error) <= deadband:
            return 0.0
        normalized_error = error / max(1.0, frame_span * 0.5)
        return clamp(gain * normalized_error, -max_step, max_step)


class FocusTrackingCondition(str, Enum):
    IDLE = "idle"
    FOCUSING = "focusing"
    AWAY = "away"
    UNSTABLE = "unstable"


@dataclass(frozen=True)
class FocusTrackingRules:
    lost_grace_frames: int = 10
    unstable_grace_frames: int = 6
    stable_recovery_frames: int = 3
    large_motion_step_degrees: float = 0.8


@dataclass(frozen=True)
class FocusTrackingDecision:
    condition: FocusTrackingCondition
    person_present: bool
    phone_present: bool
    event: str | None = None
    message: str = ""


class FocusTrackingMonitor:
    def __init__(self, rules: FocusTrackingRules | None = None) -> None:
        self.rules = rules or FocusTrackingRules()
        self._condition = FocusTrackingCondition.IDLE
        self._lost_frames = 0
        self._unstable_frames = 0
        self._stable_frames = 0
        self._last_pan_angle: float | None = None
        self._last_tilt_angle: float | None = None

    @property
    def condition(self) -> FocusTrackingCondition:
        return self._condition

    def reset(self) -> None:
        self._condition = FocusTrackingCondition.IDLE
        self._lost_frames = 0
        self._unstable_frames = 0
        self._stable_frames = 0
        self._last_pan_angle = None
        self._last_tilt_angle = None

    def update(self, state: TrackingStateEnvelope) -> FocusTrackingDecision:
        if not state.enabled or not state.tracking_active:
            self.reset()
            return FocusTrackingDecision(
                condition=FocusTrackingCondition.IDLE,
                person_present=False,
                phone_present=True,
                message="视觉跟踪未启动。",
            )

        if state.last_detection_label is None:
            self._lost_frames = max(self._lost_frames + 1, state.missed_frames)
            self._stable_frames = 0
        else:
            self._lost_frames = 0

        large_motion = self._has_large_motion(state)
        stable = state.stable_target_frames >= self.rules.stable_recovery_frames and not large_motion
        if state.last_detection_label is not None and not stable:
            self._unstable_frames += 1
        else:
            self._unstable_frames = 0

        if stable:
            self._stable_frames += 1
        else:
            self._stable_frames = 0

        previous = self._condition
        if self._lost_frames >= self.rules.lost_grace_frames:
            self._condition = FocusTrackingCondition.AWAY
            message = "视觉跟踪连续丢失目标。"
        elif self._unstable_frames >= self.rules.unstable_grace_frames:
            self._condition = FocusTrackingCondition.UNSTABLE
            message = "视觉跟踪检测到目标持续大幅移动。"
        elif self._stable_frames >= self.rules.stable_recovery_frames:
            self._condition = FocusTrackingCondition.FOCUSING
            message = "目标稳定，专注状态正常。"
        else:
            message = "视觉跟踪正在确认目标稳定性。"

        event = None
        if self._condition is not previous:
            event = self._condition.value

        return FocusTrackingDecision(
            condition=self._condition,
            person_present=self._condition is not FocusTrackingCondition.AWAY,
            phone_present=self._condition is not FocusTrackingCondition.UNSTABLE,
            event=event,
            message=message,
        )

    def _has_large_motion(self, state: TrackingStateEnvelope) -> bool:
        large_motion = False
        if self._last_pan_angle is not None and self._last_tilt_angle is not None:
            pan_step = abs(state.pan_angle - self._last_pan_angle)
            tilt_step = abs(state.tilt_angle - self._last_tilt_angle)
            large_motion = max(pan_step, tilt_step) >= self.rules.large_motion_step_degrees
        self._last_pan_angle = state.pan_angle
        self._last_tilt_angle = state.tilt_angle
        return large_motion
