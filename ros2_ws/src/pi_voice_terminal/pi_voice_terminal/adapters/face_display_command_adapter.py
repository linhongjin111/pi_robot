from __future__ import annotations

from typing import Any, Callable

from ..core.envelopes import DisplayCommandEnvelope, now_ms


class FaceDisplayCommandAdapter:
    def __init__(self, publish_command: Callable[[DisplayCommandEnvelope], None]) -> None:
        self._publish_command = publish_command

    def set_expression(
        self,
        expression: str = "",
        *,
        duration_ms: int = 2000,
        session_id: str = "",
        mode: str = "preset",
        face: dict[str, Any] | None = None,
        reason: str = "set_face_expression_tool",
    ) -> str:
        self._publish_command(
            DisplayCommandEnvelope(
                session_id=session_id,
                expression=expression,
                created_at_ms=now_ms(),
                duration_ms=duration_ms,
                mode=mode,
                face=face,
                source="tool_hub",
                reason=reason,
            )
        )
        if mode == "custom":
            return f"custom face expression set for {duration_ms}ms"
        return f"face expression set to {expression} for {duration_ms}ms"

    def close(self) -> None:
        return None
