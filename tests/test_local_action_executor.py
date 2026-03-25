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

    monkeypatch.setattr("pi_voice_terminal.core.skills.shutil.which", lambda name: "/usr/bin/amixer")

    def fake_run(command: list[str], *, check: bool, timeout: int) -> None:
        captured["command"] = command
        captured["check"] = check
        captured["timeout"] = timeout

    monkeypatch.setattr("pi_voice_terminal.core.skills.subprocess.run", fake_run)

    receipt = LocalActionExecutor(volume_control_name="PCM").execute(
        SkillAction(name="set_volume", arguments={"level": 35})
    )

    assert receipt.message == "volume set to 35%"
    assert captured["command"] == ["/usr/bin/amixer", "-q", "sset", "PCM", "35%"]
    assert captured["check"] is True
    assert captured["timeout"] == 5


def test_local_action_executor_set_led_reuses_gpio_device() -> None:
    class FakeLed:
        def __init__(self, pin: int, active_high: bool) -> None:
            self.pin = pin
            self.active_high = active_high
            self.events: list[str] = []

        def on(self) -> None:
            self.events.append("on")

        def off(self) -> None:
            self.events.append("off")

        def close(self) -> None:
            self.events.append("close")

    created: list[FakeLed] = []

    def fake_led_factory(pin: int, active_high: bool) -> FakeLed:
        led = FakeLed(pin, active_high)
        created.append(led)
        return led

    executor = LocalActionExecutor(
        volume_control_name="Master",
        led_gpio_pin=17,
        led_active_high=True,
        led_factory=fake_led_factory,
    )

    on_receipt = executor.execute(SkillAction(name="set_led", arguments={"on": True}))
    off_receipt = executor.execute(SkillAction(name="set_led", arguments={"on": False}))
    executor.close()

    assert on_receipt.message == "led on via GPIO17"
    assert off_receipt.message == "led off via GPIO17"
    assert len(created) == 1
    assert created[0].pin == 17
    assert created[0].active_high is True
    assert created[0].events == ["on", "off", "off", "close"]


def test_local_action_executor_set_led_surfaces_gpio_init_failure() -> None:
    executor = LocalActionExecutor(
        volume_control_name="Master",
        led_gpio_pin=17,
        led_active_high=True,
        led_factory=lambda _pin, _active_high: (_ for _ in ()).throw(RuntimeError("gpio missing")),
    )

    with pytest.raises(RuntimeError, match="gpio missing"):
        executor.execute(SkillAction(name="set_led", arguments={"on": True}))
