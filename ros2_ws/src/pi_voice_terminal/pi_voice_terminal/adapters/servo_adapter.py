from __future__ import annotations


class PlaceholderServoAdapter:
    def wave(self, count: int = 1) -> str:
        del count
        return "servo pending gpio wiring"

    def close(self) -> None:
        return None

