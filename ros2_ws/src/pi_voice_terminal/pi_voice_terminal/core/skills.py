from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
from time import monotonic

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


class LocalActionExecutor:
    """Prefer real local actions when the runtime supports them, otherwise degrade cleanly."""

    def __init__(self, *, volume_control_name: str = "Master") -> None:
        self._volume_control_name = volume_control_name

    def execute(self, action: SkillAction) -> SkillReceipt:
        action.validate()
        started = monotonic()
        message = self._dispatch(action)
        return SkillReceipt(
            ok=True,
            name=action.name,
            latency_ms=max(1, int((monotonic() - started) * 1000)),
            message=message,
        )

    def _dispatch(self, action: SkillAction) -> str:
        if action.name == "query_status":
            return self._query_status()

        if action.name == "set_volume":
            level = int(action.arguments["level"])
            return self._set_volume(level)

        if action.name == "set_led":
            return "led pending gpio wiring"

        if action.name == "servo_wave":
            return "servo pending gpio wiring"

        raise ValueError(f"Unsupported skill: {action.name}")

    def _query_status(self) -> str:
        loadavg = os.getloadavg()
        payload = {
            "loadavg_1m": round(loadavg[0], 2),
            "loadavg_5m": round(loadavg[1], 2),
            "loadavg_15m": round(loadavg[2], 2),
            "rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "volume_control": self._volume_control_name,
        }
        return json.dumps(payload, ensure_ascii=False)

    def _set_volume(self, level: int) -> str:
        amixer = shutil.which("amixer")
        if not amixer:
            return f"volume staged to {level}% (amixer unavailable)"

        subprocess.run(
            [amixer, "-q", "sset", self._volume_control_name, f"{level}%"],
            check=True,
            timeout=5,
        )
        return f"volume set to {level}%"
