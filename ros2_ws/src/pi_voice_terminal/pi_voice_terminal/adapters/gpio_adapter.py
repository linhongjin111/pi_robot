from __future__ import annotations

from typing import Protocol

try:
    from gpiozero import LED as GpioZeroLED
except ImportError:  # pragma: no cover - depends on runtime image.
    GpioZeroLED = None


class RgbLedDevice(Protocol):
    def set_color(self, color: str) -> None: ...

    def off(self) -> None: ...

    def close(self) -> None: ...


class GpioZeroTriColorLedAdapter:
    _COLOR_PINS = {
        "red": "red",
        "green": "green",
        "blue": "blue",
    }

    def __init__(
        self,
        red_pin: int,
        green_pin: int,
        blue_pin: int,
        active_high: bool,
    ) -> None:
        if GpioZeroLED is None:
            raise RuntimeError("gpiozero is not installed; run `uv sync --dev` or rebuild ros2_app")
        try:
            self._device = {
                "red": GpioZeroLED(red_pin, active_high=active_high),
                "green": GpioZeroLED(green_pin, active_high=active_high),
                "blue": GpioZeroLED(blue_pin, active_high=active_high),
            }
        except Exception as exc:
            raise RuntimeError(
                f"failed to initialize RGB LED on GPIO{red_pin}/GPIO{green_pin}/GPIO{blue_pin}: {exc}"
            ) from exc

    def set_color(self, color: str) -> None:
        for channel_name, channel in self._device.items():
            if channel_name == self._COLOR_PINS[color]:
                channel.on()
            else:
                channel.off()

    def off(self) -> None:
        for channel in self._device.values():
            channel.off()

    def close(self) -> None:
        for channel in self._device.values():
            channel.close()


def build_gpiozero_rgb_led(
    red_pin: int,
    green_pin: int,
    blue_pin: int,
    active_high: bool,
) -> RgbLedDevice:
    return GpioZeroTriColorLedAdapter(red_pin, green_pin, blue_pin, active_high)


class LazyRgbLedAdapter:
    def __init__(
        self,
        *,
        factory,
        red_pin: int,
        green_pin: int,
        blue_pin: int,
        active_high: bool,
    ) -> None:
        self._factory = factory
        self._red_pin = red_pin
        self._green_pin = green_pin
        self._blue_pin = blue_pin
        self._active_high = active_high
        self._device: RgbLedDevice | None = None

    def set_color(self, color: str) -> None:
        self._get_device().set_color(color)

    def off(self) -> None:
        if self._device is not None:
            self._device.off()

    def close(self) -> None:
        if self._device is None:
            return
        try:
            self._device.off()
        finally:
            self._device.close()
            self._device = None

    def _get_device(self) -> RgbLedDevice:
        if self._device is None:
            self._device = self._factory(
                self._red_pin,
                self._green_pin,
                self._blue_pin,
                self._active_high,
            )
        return self._device


def build_lazy_gpiozero_rgb_led(
    red_pin: int,
    green_pin: int,
    blue_pin: int,
    active_high: bool,
    *,
    factory=build_gpiozero_rgb_led,
) -> LazyRgbLedAdapter:
    return LazyRgbLedAdapter(
        factory=factory,
        red_pin=red_pin,
        green_pin=green_pin,
        blue_pin=blue_pin,
        active_high=active_high,
    )
