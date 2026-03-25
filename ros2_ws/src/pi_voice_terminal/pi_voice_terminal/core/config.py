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


def _read_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class EndpointConfig:
    whisper_base_url: str
    openclaw_ws_url: str
    openclaw_token: str | None
    piper_base_url: str
    assistant_log_dir: str
    playback_enabled: bool
    audio_capture_device: str
    audio_capture_seconds: int
    audio_sample_rate_hz: int
    audio_channels: int
    vad_frame_ms: int
    vad_rms_threshold: int
    vad_preroll_ms: int
    vad_postroll_ms: int
    volume_control_name: str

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
            audio_capture_device=os.environ.get("AUDIO_CAPTURE_DEVICE", "default"),
            audio_capture_seconds=_read_int_env("AUDIO_CAPTURE_SECONDS", 6),
            audio_sample_rate_hz=_read_int_env("AUDIO_SAMPLE_RATE_HZ", 16000),
            audio_channels=_read_int_env("AUDIO_CHANNELS", 1),
            vad_frame_ms=_read_int_env("VAD_FRAME_MS", 32),
            vad_rms_threshold=_read_int_env("VAD_RMS_THRESHOLD", 450),
            vad_preroll_ms=_read_int_env("VAD_PREROLL_MS", 160),
            vad_postroll_ms=_read_int_env("VAD_POSTROLL_MS", 240),
            volume_control_name=os.environ.get("ASSISTANT_VOLUME_CONTROL", "Master"),
        )
