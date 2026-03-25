from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _read_optional_text_file(path: str | None) -> str | None:
    if not path:
        return None
    candidate = Path(path).expanduser()
    if not candidate.exists():
        return None
    value = candidate.read_text(encoding="utf-8").strip()
    return value or None


@dataclass(frozen=True)
class EndpointConfig:
    whisper_base_url: str
    openclaw_ws_url: str
    openclaw_token: str | None
    piper_base_url: str
    assistant_log_dir: str
    playback_enabled: bool

    @classmethod
    def from_env(cls) -> "EndpointConfig":
        token = os.environ.get("OPENCLAW_TOKEN") or _read_optional_text_file(
            os.environ.get("OPENCLAW_TOKEN_FILE")
        )
        return cls(
            whisper_base_url=os.environ.get("WHISPER_BASE_URL", "http://127.0.0.1:8081"),
            openclaw_ws_url=os.environ.get("OPENCLAW_WS_URL", "ws://127.0.0.1:18789"),
            openclaw_token=token,
            piper_base_url=os.environ.get("PIPER_BASE_URL", "http://127.0.0.1:5000"),
            assistant_log_dir=os.environ.get("ASSISTANT_LOG_DIR", "/tmp/pi-voice-terminal"),
            playback_enabled=os.environ.get("ASSISTANT_PLAYBACK_ENABLED", "true").lower()
            not in {"0", "false", "no"},
        )
