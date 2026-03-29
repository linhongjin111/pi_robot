from __future__ import annotations

from .base import BoardProfile, CapabilityBinding


class Rpi4VoiceHatBoardProfile(BoardProfile):
    def __init__(
        self,
        *,
        volume_control_name: str = "Master",
        led_red_gpio_pin: int = 17,
        led_green_gpio_pin: int = 27,
        led_blue_gpio_pin: int = 22,
        led_default_color: str = "red",
        led_active_high: bool = True,
    ) -> None:
        super().__init__(
            name="rpi4_voice_hat",
            capability_bindings=[
                CapabilityBinding(
                    capability_name="query_status",
                    adapter_name="system",
                    config={"volume_control_name": volume_control_name},
                ),
                CapabilityBinding(
                    capability_name="set_volume",
                    adapter_name="system",
                    config={"volume_control_name": volume_control_name},
                ),
                CapabilityBinding(
                    capability_name="set_led",
                    adapter_name="gpio",
                    config={
                        "red_pin": led_red_gpio_pin,
                        "green_pin": led_green_gpio_pin,
                        "blue_pin": led_blue_gpio_pin,
                        "default_color": led_default_color,
                        "active_high": led_active_high,
                    },
                ),
                CapabilityBinding(
                    capability_name="servo_wave",
                    adapter_name="servo",
                    config={},
                ),
            ],
        )

