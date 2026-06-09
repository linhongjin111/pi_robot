from __future__ import annotations

from pathlib import Path
from time import time


def normalize_camera_rotate_degrees(value: int) -> int:
    normalized = int(value) % 360
    return normalized if normalized in {0, 90, 180, 270} else 0


def apply_camera_rotation(frame, rotate_degrees: int):
    rotate_degrees = normalize_camera_rotate_degrees(rotate_degrees)
    if rotate_degrees == 0 or frame is None:
        return frame

    import cv2  # type: ignore[import-not-found]

    if rotate_degrees == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rotate_degrees == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)


class UsbCameraSnapshotAdapter:
    def __init__(
        self,
        *,
        camera_index: int,
        width: int,
        height: int,
        fps: int,
        output_dir: str,
        rotate_degrees: int = 0,
    ) -> None:
        self._camera_index = camera_index
        self._width = width
        self._height = height
        self._fps = fps
        self._rotate_degrees = normalize_camera_rotate_degrees(rotate_degrees)
        self._output_dir = Path(output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)

    def capture_frame(self):
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError:
            return None

        cap = cv2.VideoCapture(self._camera_index)
        if not cap.isOpened():
            cap.release()
            return None
        try:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
            cap.set(cv2.CAP_PROP_FPS, self._fps)
            frame = None
            for _ in range(10):
                ok, candidate = cap.read()
                if ok:
                    frame = candidate
            return apply_camera_rotation(frame, self._rotate_degrees)
        finally:
            cap.release()

    def capture_snapshot(self, *, reason: str) -> str | None:
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError:
            return None

        frame = self.capture_frame()
        if frame is None:
            return None
        safe_reason = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in reason) or "snapshot"
        path = self._output_dir / f"focus_{safe_reason}_{int(time() * 1000)}.jpg"
        ok = cv2.imwrite(str(path), frame)
        return str(path) if ok else None


def parse_normalized_roi(raw: str) -> tuple[float, float, float, float]:
    try:
        x, y, width, height = [float(item.strip()) for item in raw.split(",", 3)]
    except Exception:
        return 0.62, 0.58, 0.32, 0.34
    x = min(0.95, max(0.0, x))
    y = min(0.95, max(0.0, y))
    width = min(1.0 - x, max(0.01, width))
    height = min(1.0 - y, max(0.01, height))
    return x, y, width, height


class PhoneRoiDetector:
    def __init__(self, *, roi: str, edge_threshold: float) -> None:
        self._roi = parse_normalized_roi(roi)
        self._edge_threshold = edge_threshold

    def detect(self, frame) -> tuple[bool, float]:
        if frame is None:
            return False, 0.0
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError:
            return False, 0.0

        height, width = frame.shape[:2]
        x, y, roi_width, roi_height = self._roi
        left = int(width * x)
        top = int(height * y)
        right = max(left + 1, int(width * (x + roi_width)))
        bottom = max(top + 1, int(height * (y + roi_height)))
        crop = frame[top:bottom, left:right]
        if crop.size == 0:
            return False, 0.0
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 60, 140)
        edge_ratio = float((edges > 0).mean())
        return edge_ratio >= self._edge_threshold, min(1.0, edge_ratio / self._edge_threshold)
