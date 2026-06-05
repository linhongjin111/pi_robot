from __future__ import annotations

from typing import Protocol


class FaceDisplayDevice(Protocol):
    def show_expression(self, expression: str, *, frame_index: int = 0) -> None: ...

    def clear(self) -> None: ...

    def close(self) -> None: ...


class NullFaceDisplayAdapter:
    def __init__(self) -> None:
        self.last_expression = "neutral"
        self.last_frame_index = 0

    def show_expression(self, expression: str, *, frame_index: int = 0) -> None:
        self.last_expression = expression
        self.last_frame_index = frame_index

    def clear(self) -> None:
        self.last_expression = "neutral"

    def close(self) -> None:
        self.clear()


class _MonoCanvas:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self._pixels = bytearray(width * height)

    def rect(self, x: int, y: int, width: int, height: int, *, value: int = 1) -> None:
        for py in range(max(0, y), min(self.height, y + height)):
            offset = py * self.width
            for px in range(max(0, x), min(self.width, x + width)):
                self._pixels[offset + px] = value

    def ellipse(self, cx: int, cy: int, rx: int, ry: int, *, value: int = 1) -> None:
        if rx <= 0 or ry <= 0:
            return
        for py in range(max(0, cy - ry), min(self.height, cy + ry + 1)):
            for px in range(max(0, cx - rx), min(self.width, cx + rx + 1)):
                dx = (px - cx) / rx
                dy = (py - cy) / ry
                if dx * dx + dy * dy <= 1.0:
                    self._pixels[py * self.width + px] = value

    def line(self, x0: int, y0: int, x1: int, y1: int, *, value: int = 1) -> None:
        dx = abs(x1 - x0)
        sx = 1 if x0 < x1 else -1
        dy = -abs(y1 - y0)
        sy = 1 if y0 < y1 else -1
        error = dx + dy
        x, y = x0, y0
        while True:
            if 0 <= x < self.width and 0 <= y < self.height:
                self._pixels[y * self.width + x] = value
            if x == x1 and y == y1:
                return
            e2 = 2 * error
            if e2 >= dy:
                error += dy
                x += sx
            if e2 <= dx:
                error += dx
                y += sy

    def to_ssd1306_pages(self) -> bytes:
        pages = bytearray()
        for page in range((self.height + 7) // 8):
            for x in range(self.width):
                value = 0
                for bit in range(8):
                    y = page * 8 + bit
                    if y < self.height and self._pixels[y * self.width + x]:
                        value |= 1 << bit
                pages.append(value)
        return bytes(pages)


def render_face_expression(expression: str, *, width: int, height: int, frame_index: int = 0) -> bytes:
    canvas = _MonoCanvas(width, height)
    center_y = height // 2
    left_eye_x = width // 3
    right_eye_x = (width * 2) // 3
    eye_y = max(12, height // 3)
    mouth_y = min(height - 14, (height * 2) // 3 + 4)
    blink = expression == "neutral" and frame_index % 48 in {0, 1}

    if expression == "thinking":
        dot_y = center_y
        phase = frame_index % 3
        for index, x in enumerate((left_eye_x - 10, width // 2, right_eye_x + 10)):
            radius = 3 + (1 if index == phase else 0)
            canvas.ellipse(x, dot_y, radius, radius, value=1)
        return canvas.to_ssd1306_pages()

    if expression == "listening":
        bob_phase = frame_index % 12
        eye_bob = -1 if bob_phase < 4 else 0 if bob_phase < 8 else 1
        cute_eye_y = eye_y + eye_bob

        canvas.ellipse(left_eye_x, cute_eye_y, 8, 10)
        canvas.ellipse(right_eye_x, cute_eye_y, 8, 10)
        canvas.ellipse(left_eye_x - 3, cute_eye_y - 4, 2, 3, value=0)
        canvas.ellipse(right_eye_x - 3, cute_eye_y - 4, 2, 3, value=0)

        cheek_y = mouth_y - 4
        canvas.ellipse(left_eye_x - 18, cheek_y, 3, 2)
        canvas.ellipse(right_eye_x + 18, cheek_y, 3, 2)

        omega_y = mouth_y - 2
        for delta in range(2):
            canvas.line(width // 2 - 10, omega_y + delta, width // 2 - 5, omega_y + 5 + delta)
            canvas.line(width // 2 - 5, omega_y + 5 + delta, width // 2, omega_y + 1 + delta)
            canvas.line(width // 2, omega_y + 1 + delta, width // 2 + 5, omega_y + 5 + delta)
            canvas.line(width // 2 + 5, omega_y + 5 + delta, width // 2 + 10, omega_y + delta)
        return canvas.to_ssd1306_pages()

    if blink:
        canvas.rect(left_eye_x - 10, eye_y, 20, 3)
        canvas.rect(right_eye_x - 10, eye_y, 20, 3)
    elif expression == "sad":
        canvas.line(left_eye_x - 12, eye_y - 5, left_eye_x + 10, eye_y + 5)
        canvas.line(right_eye_x - 10, eye_y + 5, right_eye_x + 12, eye_y - 5)
    elif expression == "surprised":
        canvas.ellipse(left_eye_x, eye_y, 8, 10)
        canvas.ellipse(right_eye_x, eye_y, 8, 10)
    elif expression == "error":
        canvas.line(left_eye_x - 8, eye_y - 8, left_eye_x + 8, eye_y + 8)
        canvas.line(left_eye_x + 8, eye_y - 8, left_eye_x - 8, eye_y + 8)
        canvas.line(right_eye_x - 8, eye_y - 8, right_eye_x + 8, eye_y + 8)
        canvas.line(right_eye_x + 8, eye_y - 8, right_eye_x - 8, eye_y + 8)
    else:
        canvas.ellipse(left_eye_x, eye_y, 8, 10)
        canvas.ellipse(right_eye_x, eye_y, 8, 10)

    if expression == "speaking":
        mouth_open = 4 + ((frame_index % 4) * 2)
        canvas.ellipse(width // 2, mouth_y, 18, mouth_open)
    elif expression == "happy":
        for delta in range(4):
            canvas.line(width // 2 - 22, mouth_y - delta, width // 2 - 8, mouth_y + 8 - delta)
            canvas.line(width // 2 - 8, mouth_y + 8 - delta, width // 2 + 8, mouth_y + 8 - delta)
            canvas.line(width // 2 + 8, mouth_y + 8 - delta, width // 2 + 22, mouth_y - delta)
    elif expression == "sad":
        for delta in range(3):
            canvas.line(width // 2 - 20, mouth_y + 8 + delta, width // 2, mouth_y - 2 + delta)
            canvas.line(width // 2, mouth_y - 2 + delta, width // 2 + 20, mouth_y + 8 + delta)
    elif expression == "surprised":
        canvas.ellipse(width // 2, mouth_y, 8, 10)
    elif expression == "error":
        canvas.rect(width // 2 - 16, mouth_y, 32, 3)
    else:
        canvas.rect(width // 2 - 16, mouth_y, 32, 3)

    return canvas.to_ssd1306_pages()


class Ssd1306I2cFaceDisplayAdapter:
    def __init__(
        self,
        *,
        bus: int,
        address: int,
        width: int = 128,
        height: int = 64,
        brightness: int = 64,
    ) -> None:
        try:
            from smbus2 import SMBus
        except ImportError as exc:  # pragma: no cover - depends on runtime image.
            raise RuntimeError("smbus2 is not installed; rebuild ros2_app or disable face display") from exc

        if height % 8 != 0:
            raise ValueError("SSD1306 display height must be divisible by 8")
        self._bus = SMBus(bus)
        self._address = address
        self._width = width
        self._height = height
        self._initialize(max(0, min(255, brightness)))

    def show_expression(self, expression: str, *, frame_index: int = 0) -> None:
        self._write_frame(
            render_face_expression(
                expression,
                width=self._width,
                height=self._height,
                frame_index=frame_index,
            )
        )

    def clear(self) -> None:
        self._write_frame(bytes(self._width * (self._height // 8)))

    def close(self) -> None:
        try:
            self.clear()
        finally:
            self._bus.close()

    def _initialize(self, brightness: int) -> None:
        com_pins = 0x12 if self._height >= 64 else 0x02
        commands = [
            0xAE,
            0xD5,
            0x80,
            0xA8,
            self._height - 1,
            0xD3,
            0x00,
            0x40,
            0x8D,
            0x14,
            0x20,
            0x00,
            0xA1,
            0xC8,
            0xDA,
            com_pins,
            0x81,
            brightness,
            0xD9,
            0xF1,
            0xDB,
            0x40,
            0xA4,
            0xA6,
            0xAF,
        ]
        for command in commands:
            self._command(command)
        self.clear()

    def _command(self, command: int) -> None:
        self._bus.write_byte_data(self._address, 0x00, command)

    def _write_frame(self, frame: bytes) -> None:
        self._command(0x21)
        self._command(0)
        self._command(self._width - 1)
        self._command(0x22)
        self._command(0)
        self._command((self._height // 8) - 1)
        for start in range(0, len(frame), 16):
            self._bus.write_i2c_block_data(self._address, 0x40, list(frame[start : start + 16]))
