import json

import pytest

from pi_voice_terminal.core.contracts import SkillAction
from pi_voice_terminal.core.skills import LocalActionExecutor


def test_local_action_executor_query_status_returns_json_payload() -> None:
    receipt = LocalActionExecutor(volume_control_name="Master").execute(
        SkillAction(name="query_status", arguments={})
    )

    payload = json.loads(receipt.message)
    assert receipt.ok is True
    assert payload["volume_control"] == "Master"
    assert "rss_kb" in payload


def test_local_action_executor_set_volume_uses_amixer(monkeypatch) -> None:
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        "pi_voice_terminal.adapters.system_adapter.shutil.which",
        lambda name: "/usr/bin/amixer",
    )

    def fake_run(command: list[str], *, check: bool, timeout: int) -> None:
        captured["command"] = command
        captured["check"] = check
        captured["timeout"] = timeout

    monkeypatch.setattr("pi_voice_terminal.adapters.system_adapter.subprocess.run", fake_run)

    receipt = LocalActionExecutor(volume_control_name="PCM").execute(
        SkillAction(name="set_volume", arguments={"level": 35})
    )

    assert receipt.message == "volume set to 35%"
    assert captured["command"] == ["/usr/bin/amixer", "-q", "sset", "PCM", "35%"]
    assert captured["check"] is True
    assert captured["timeout"] == 5


def test_local_action_executor_set_led_reuses_gpio_device() -> None:
    class FakeRgbLed:
        def __init__(self, red_pin: int, green_pin: int, blue_pin: int, active_high: bool) -> None:
            self.red_pin = red_pin
            self.green_pin = green_pin
            self.blue_pin = blue_pin
            self.active_high = active_high
            self.events: list[str] = []

        def set_color(self, color: str) -> None:
            self.events.append(color)

        def off(self) -> None:
            self.events.append("off")

        def close(self) -> None:
            self.events.append("close")

    created: list[FakeRgbLed] = []

    def fake_led_factory(red_pin: int, green_pin: int, blue_pin: int, active_high: bool) -> FakeRgbLed:
        led = FakeRgbLed(red_pin, green_pin, blue_pin, active_high)
        created.append(led)
        return led

    executor = LocalActionExecutor(
        volume_control_name="Master",
        led_red_gpio_pin=17,
        led_green_gpio_pin=27,
        led_blue_gpio_pin=22,
        led_default_color="red",
        led_active_high=True,
        led_factory=fake_led_factory,
    )

    on_receipt = executor.execute(SkillAction(name="set_led", arguments={"on": True, "color": "green"}))
    default_receipt = executor.execute(SkillAction(name="set_led", arguments={"on": True}))
    off_receipt = executor.execute(SkillAction(name="set_led", arguments={"on": False}))
    executor.close()

    assert on_receipt.message == "rgb led green on via GPIO17/GPIO27/GPIO22"
    assert default_receipt.message == "rgb led red on via GPIO17/GPIO27/GPIO22"
    assert off_receipt.message == "rgb led off via GPIO17/GPIO27/GPIO22"
    assert len(created) == 1
    assert created[0].red_pin == 17
    assert created[0].green_pin == 27
    assert created[0].blue_pin == 22
    assert created[0].active_high is True
    assert created[0].events == ["green", "red", "off", "off", "close"]


def test_local_action_executor_set_led_surfaces_gpio_init_failure() -> None:
    executor = LocalActionExecutor(
        volume_control_name="Master",
        led_red_gpio_pin=17,
        led_green_gpio_pin=27,
        led_blue_gpio_pin=22,
        led_default_color="red",
        led_active_high=True,
        led_factory=lambda _red, _green, _blue, _active_high: (_ for _ in ()).throw(
            RuntimeError("gpio missing")
        ),
    )

    with pytest.raises(RuntimeError, match="gpio missing"):
        executor.execute(SkillAction(name="set_led", arguments={"on": True}))
