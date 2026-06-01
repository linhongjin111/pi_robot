from __future__ import annotations

from typing import Callable

from ..core.envelopes import TrackingCommandEnvelope, now_ms


class PlaceholderServoAdapter:
    def start_tracking(self, target_label: str = "person") -> str:
        return f"tracking pending gpio wiring for {target_label}"

    def stop_tracking(self) -> str:
        return "tracking pending gpio wiring"

    def wave(self, count: int = 1) -> str:
        del count
        return "servo pending gpio wiring"

    def shake(self, count: int = 1) -> str:
        del count
        return "servo pending gpio wiring"

    def nod(self, count: int = 1) -> str:
        del count
        return "servo pending gpio wiring"

    def close(self) -> None:
        return None


class TrackingServoAdapter:
    def __init__(self, publish_command: Callable[[TrackingCommandEnvelope], None]) -> None:
        self._publish_command = publish_command

    def start_tracking(self, target_label: str = "person") -> str:
        label = target_label.strip().lower() if isinstance(target_label, str) else "person"
        if label not in {"person", "face"}:
            label = "person"
        self._publish_command(
            TrackingCommandEnvelope(
                command="start",
                created_at_ms=now_ms(),
                target_label=label,
                reason="start_tracking_tool",
                source="tool_hub",
            )
        )
        return f"tracking started for {label}"

    def stop_tracking(self) -> str:
        self._publish_command(
            TrackingCommandEnvelope(
                command="stop",
                created_at_ms=now_ms(),
                reason="stop_tracking_tool",
                source="tool_hub",
            )
        )
        return "tracking stopped"

    def wave(self, count: int = 1) -> str:
        return self._publish_gesture(command="wave", count=count, reason="servo_wave_tool")

    def shake(self, count: int = 1) -> str:
        return self._publish_gesture(command="shake", count=count, reason="servo_shake_tool")

    def nod(self, count: int = 2) -> str:
        return self._publish_gesture(command="nod", count=count, reason="servo_nod_tool")

    def _publish_gesture(self, *, command: str, count: int, reason: str) -> str:
        cycles = max(1, min(3, int(count)))
        self._publish_command(
            TrackingCommandEnvelope(
                command=command,
                created_at_ms=now_ms(),
                count=cycles,
                reason=reason,
                source="tool_hub",
            )
        )
        return f"servo {command} requested x{cycles}"

    def close(self) -> None:
        return None
