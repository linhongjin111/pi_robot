from __future__ import annotations

from typing import Callable

from ..adapters.gpio_adapter import (
    GpioZeroTriColorLedAdapter,
    RgbLedDevice,
    build_gpiozero_rgb_led,
    build_lazy_gpiozero_rgb_led,
)
from ..adapters.servo_adapter import PlaceholderServoAdapter
from ..adapters.system_adapter import SystemControlAdapter
from ..boards.rpi4_voice_hat import Rpi4VoiceHatBoardProfile
from .capability_registry import default_capability_registry
from .contracts import SkillAction, SkillReceipt, normalize_led_color
from .tool_hub import ToolHub

__all__ = [
    "DryRunActionExecutor",
    "LocalActionExecutor",
    "GpioZeroTriColorLedAdapter",
    "RgbLedDevice",
    "build_gpiozero_rgb_led",
    "build_lazy_gpiozero_rgb_led",
]


class DryRunActionExecutor:
    """Local executor skeleton that enforces the skill whitelist without touching hardware."""

    def execute(self, action: SkillAction) -> SkillReceipt:
        normalized_action = action.normalized()

        messages = {
            "set_led": "led toggled",
            "servo_wave": "servo waved",
            "servo_shake": "servo shook",
            "servo_nod": "servo nodded",
            "start_tracking": "tracking started",
            "stop_tracking": "tracking stopped",
            "query_status": "status queried",
            "set_volume": "volume updated",
        }
        return SkillReceipt(
            ok=True,
            name=normalized_action.name,
            latency_ms=10,
            message=messages[normalized_action.name],
        )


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
        tool_hub: ToolHub | None = None,
    ) -> None:
        self._owns_tool_hub = tool_hub is None
        if tool_hub is not None:
            self._tool_hub = tool_hub
            return

        led_device_factory = led_factory or build_gpiozero_rgb_led
        self._tool_hub = ToolHub(
            registry=default_capability_registry(),
            board_profile=Rpi4VoiceHatBoardProfile(
                volume_control_name=volume_control_name,
                led_red_gpio_pin=led_red_gpio_pin,
                led_green_gpio_pin=led_green_gpio_pin,
                led_blue_gpio_pin=led_blue_gpio_pin,
                led_default_color=normalize_led_color(led_default_color) or "red",
                led_active_high=led_active_high,
            ),
            adapters={
                "system": SystemControlAdapter(volume_control_name=volume_control_name),
                "gpio": build_lazy_gpiozero_rgb_led(
                    led_red_gpio_pin,
                    led_green_gpio_pin,
                    led_blue_gpio_pin,
                    led_active_high,
                    factory=led_device_factory,
                ),
                "servo": PlaceholderServoAdapter(),
            },
        )

    @property
    def tool_hub(self) -> ToolHub:
        return self._tool_hub

    def close(self) -> None:
        if not self._owns_tool_hub:
            return
        self._tool_hub.close()

    def execute(self, action: SkillAction) -> SkillReceipt:
        return self._tool_hub.execute_skill_action(action)
