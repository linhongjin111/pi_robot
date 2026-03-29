from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .capability_registry import default_capability_registry

SUPPORTED_SKILLS = frozenset(
    capability.legacy_action_name
    for capability in default_capability_registry().list_function_capabilities()
    if capability.legacy_action_name
)
LED_COLOR_ALIASES = {
    "red": "red",
    "r": "red",
    "红": "red",
    "红色": "red",
    "green": "green",
    "g": "green",
    "绿": "green",
    "绿色": "green",
    "blue": "blue",
    "b": "blue",
    "蓝": "blue",
    "蓝色": "blue",
}


def normalize_led_color(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return LED_COLOR_ALIASES.get(value.strip().lower())


@dataclass(frozen=True)
class SkillAction:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        self.normalized()

    def normalized(self) -> "SkillAction":
        capability, normalized_arguments = default_capability_registry().normalize_legacy_action_arguments(
            self.name,
            self.arguments,
        )
        normalized_name = capability.legacy_action_name or capability.name
        return SkillAction(name=normalized_name, arguments=normalized_arguments)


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
