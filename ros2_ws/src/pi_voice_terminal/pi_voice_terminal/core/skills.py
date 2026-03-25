from __future__ import annotations

from .contracts import SkillAction, SkillReceipt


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
