from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess


class SystemControlAdapter:
    def __init__(self, *, volume_control_name: str = "Master") -> None:
        self._volume_control_name = volume_control_name

    @property
    def volume_control_name(self) -> str:
        return self._volume_control_name

    def query_status_payload(self) -> dict[str, object]:
        loadavg = os.getloadavg()
        return {
            "loadavg_1m": round(loadavg[0], 2),
            "loadavg_5m": round(loadavg[1], 2),
            "loadavg_15m": round(loadavg[2], 2),
            "rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "volume_control": self._volume_control_name,
        }

    def query_status_text(self) -> str:
        return json.dumps(self.query_status_payload(), ensure_ascii=False)

    def set_volume(self, level: int) -> str:
        amixer = shutil.which("amixer")
        if not amixer:
            return f"volume staged to {level}% (amixer unavailable)"

        subprocess.run(
            [amixer, "-q", "sset", self._volume_control_name, f"{level}%"],
            check=True,
            timeout=5,
        )
        return f"volume set to {level}%"

    def close(self) -> None:
        return None

