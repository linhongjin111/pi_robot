from __future__ import annotations

import math
import random

try:
    from gpiozero import DistanceSensor
except ImportError:  # pragma: no cover - hardware dependency.
    DistanceSensor = None


class HcSr04DistanceAdapter:
    def __init__(self, *, trigger_pin: int, echo_pin: int, max_distance_cm: float = 200.0) -> None:
        if DistanceSensor is None:
            raise RuntimeError("gpiozero is not installed; HC-SR04 distance sensor is unavailable")
        self._sensor = DistanceSensor(
            echo=echo_pin,
            trigger=trigger_pin,
            max_distance=max_distance_cm / 100.0,
            queue_len=3,
            partial=True,
        )

    def read_cm(self) -> float | None:
        try:
            distance_cm = float(self._sensor.distance) * 100.0
        except Exception:
            return None
        if not math.isfinite(distance_cm):
            return None
        return distance_cm

    def close(self) -> None:
        self._sensor.close()


class SimulatedDistanceAdapter:
    def __init__(self, *, baseline_cm: float = 45.0, noise_cm: float = 3.0) -> None:
        self._baseline_cm = baseline_cm
        self._noise_cm = noise_cm

    def read_cm(self) -> float:
        return max(3.0, self._baseline_cm + random.gauss(0.0, self._noise_cm))

    def close(self) -> None:
        pass
