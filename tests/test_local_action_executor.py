import json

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
