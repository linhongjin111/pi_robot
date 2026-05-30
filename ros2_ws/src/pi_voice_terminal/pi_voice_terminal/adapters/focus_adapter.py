from __future__ import annotations

import json
from typing import Callable

from ..core.envelopes import FocusCommandEnvelope, now_ms


class FocusCommandAdapter:
    def __init__(self, publish_command: Callable[[FocusCommandEnvelope], None]) -> None:
        self._publish_command = publish_command
        self._last_status: dict[str, object] = {"state": "idle", "message": "暂无专注任务。"}

    def start(self, duration_minutes: int, mode: str) -> str:
        self._publish_command(
            FocusCommandEnvelope(
                command="start",
                created_at_ms=now_ms(),
                duration_minutes=duration_minutes,
                mode=mode,
            )
        )
        return f"focus session start requested for {duration_minutes} minutes"

    def pause(self) -> str:
        self._publish_command(FocusCommandEnvelope(command="pause", created_at_ms=now_ms()))
        return "focus session pause requested"

    def resume(self) -> str:
        self._publish_command(FocusCommandEnvelope(command="resume", created_at_ms=now_ms()))
        return "focus session resume requested"

    def stop(self) -> str:
        self._publish_command(FocusCommandEnvelope(command="stop", created_at_ms=now_ms()))
        return "focus session stop requested"

    def query_status_text(self) -> str:
        self._publish_command(FocusCommandEnvelope(command="query", created_at_ms=now_ms()))
        return json.dumps(self._last_status, ensure_ascii=False)

    def update_status(self, payload: dict[str, object]) -> None:
        self._last_status = dict(payload)
