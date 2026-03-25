from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


SUPPORTED_SKILLS = {"set_led", "servo_wave", "query_status", "set_volume"}


@dataclass(frozen=True)
class SkillAction:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.name not in SUPPORTED_SKILLS:
            raise ValueError(f"Unsupported skill: {self.name}")

        if self.name == "set_led":
            on = self.arguments.get("on")
            if not isinstance(on, bool):
                raise ValueError("set_led requires boolean arguments.on")

        elif self.name == "servo_wave":
            count = self.arguments.get("count", 1)
            if not isinstance(count, int) or not 1 <= count <= 3:
                raise ValueError("servo_wave requires integer arguments.count in [1, 3]")

        elif self.name == "query_status":
            if self.arguments:
                raise ValueError("query_status expects an empty arguments object")

        elif self.name == "set_volume":
            level = self.arguments.get("level")
            if not isinstance(level, int) or not 0 <= level <= 100:
                raise ValueError("set_volume requires integer arguments.level in [0, 100]")


@dataclass(frozen=True)
class DialogReply:
    reply_text: str
    actions: list[SkillAction] = field(default_factory=list)
    session_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "reply_text": self.reply_text,
            "actions": [{"name": action.name, "arguments": action.arguments} for action in self.actions],
            "session_id": self.session_id,
        }


@dataclass(frozen=True)
class SkillReceipt:
    ok: bool
    name: str
    latency_ms: int
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "name": self.name,
            "latency_ms": self.latency_ms,
            "message": self.message,
        }
