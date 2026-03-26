from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
from time import monotonic
from typing import Callable, Protocol

try:
    from gpiozero import LED as GpioZeroLED
except ImportError:
    GpioZeroLED = None

from .contracts import SkillAction, SkillReceipt, normalize_led_color


class DryRunActionExecutor:
    """Local executor skeleton that enforces the skill whitelist without touching hardware."""

    def execute(self, action: SkillAction) -> SkillReceipt:
        action.validate()

        messages = {
            "set_led": "led toggled",
            "servo_wave": "servo waved",
            "query_status": "status queried",
            "set_volume": "volume updated",
        }
        return SkillReceipt(
            ok=True,
            name=action.name,
            latency_ms=10,
            message=messages[action.name],
        )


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


def _build_gpiozero_rgb_led(
    red_pin: int,
    green_pin: int,
    blue_pin: int,
    active_high: bool,
) -> RgbLedDevice:
    return GpioZeroTriColorLedAdapter(red_pin, green_pin, blue_pin, active_high)


class LocalActionExecutor:
    """Prefer real local actions when the runtime supports them, otherwise degrade cleanly."""

    def __init__(
        self,
        *,
        volume_control_name: str = "Master",
        led_red_gpio_pin: int = 17,
        led_green_gpio_pin: int = 27,
        led_blue_gpio_pin: int = 22,
        led_default_color: str = "red",
        led_active_high: bool = True,
        led_factory: Callable[[int, int, int, bool], RgbLedDevice] | None = None,
    ) -> None:
        self._volume_control_name = volume_control_name
        self._led_red_gpio_pin = led_red_gpio_pin
        self._led_green_gpio_pin = led_green_gpio_pin
        self._led_blue_gpio_pin = led_blue_gpio_pin
        self._led_default_color = normalize_led_color(led_default_color) or "red"
        self._led_active_high = led_active_high
        self._led_factory = led_factory or _build_gpiozero_rgb_led
        self._led_device: RgbLedDevice | None = None

    def close(self) -> None:
        led_device = self._led_device
        self._led_device = None
        if led_device is None:
            return

        try:
            led_device.off()
        finally:
            led_device.close()

    def execute(self, action: SkillAction) -> SkillReceipt:
        action.validate()
        started = monotonic()
        message = self._dispatch(action)
        return SkillReceipt(
            ok=True,
            name=action.name,
            latency_ms=max(1, int((monotonic() - started) * 1000)),
            message=message,
        )

    def _dispatch(self, action: SkillAction) -> str:
        if action.name == "query_status":
            return self._query_status()

        if action.name == "set_volume":
            level = int(action.arguments["level"])
            return self._set_volume(level)

        if action.name == "set_led":
            on = bool(action.arguments["on"])
            color = normalize_led_color(action.arguments.get("color")) or self._led_default_color
            return self._set_led(on, color)

        if action.name == "servo_wave":
            return "servo pending gpio wiring"

        raise ValueError(f"Unsupported skill: {action.name}")

    def _query_status(self) -> str:
        loadavg = os.getloadavg()
        payload = {
            "loadavg_1m": round(loadavg[0], 2),
            "loadavg_5m": round(loadavg[1], 2),
            "loadavg_15m": round(loadavg[2], 2),
            "rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "volume_control": self._volume_control_name,
        }
        return json.dumps(payload, ensure_ascii=False)

    def _set_volume(self, level: int) -> str:
        amixer = shutil.which("amixer")
        if not amixer:
            return f"volume staged to {level}% (amixer unavailable)"

        subprocess.run(
            [amixer, "-q", "sset", self._volume_control_name, f"{level}%"],
            check=True,
            timeout=5,
        )
        return f"volume set to {level}%"

    def _set_led(self, on: bool, color: str) -> str:
        led_device = self._get_led_device()
        if on:
            led_device.set_color(color)
            return (
                f"rgb led {color} on via "
                f"GPIO{self._led_red_gpio_pin}/GPIO{self._led_green_gpio_pin}/GPIO{self._led_blue_gpio_pin}"
            )

        led_device.off()
        return (
            "rgb led off via "
            f"GPIO{self._led_red_gpio_pin}/GPIO{self._led_green_gpio_pin}/GPIO{self._led_blue_gpio_pin}"
        )

    def _get_led_device(self) -> RgbLedDevice:
        if self._led_device is None:
            self._led_device = self._led_factory(
                self._led_red_gpio_pin,
                self._led_green_gpio_pin,
                self._led_blue_gpio_pin,
                self._led_active_high,
            )
        return self._led_device
