from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class EndpointConfig:
    whisper_base_url: str
    openclaw_ws_url: str
    openclaw_token: str | None
    piper_base_url: str

    @classmethod
    def from_env(cls) -> "EndpointConfig":
        return cls(
            whisper_base_url=os.environ.get("WHISPER_BASE_URL", "http://127.0.0.1:8081"),
            openclaw_ws_url=os.environ.get("OPENCLAW_WS_URL", "ws://127.0.0.1:18789"),
            openclaw_token=os.environ.get("OPENCLAW_TOKEN") or None,
            piper_base_url=os.environ.get("PIPER_BASE_URL", "http://127.0.0.1:5000"),
        )
