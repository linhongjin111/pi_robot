from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .contracts import normalize_led_color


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


def _read_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _normalize_channel_select(value: str | None) -> str:
    normalized = (value or "left").strip().lower()
    if normalized in {"left", "right"}:
        return normalized
    return "left"


def _read_csv_env(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if raw is None:
        return ()

    values: list[str] = []
    seen: set[str] = set()
    for item in raw.split(","):
        normalized = item.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        values.append(normalized)
    return tuple(values)


@dataclass(frozen=True)
class EndpointConfig:
    whisper_base_url: str
    openclaw_ws_url: str
    openclaw_token: str | None
    openclaw_client_state_dir: str
    openclaw_chat_timeout_ms: int
    openclaw_idle_after_content_ms: int
    piper_base_url: str
    assistant_log_dir: str
    playback_enabled: bool
    audio_capture_device: str
    audio_playback_device: str
    audio_capture_source_sample_rate_hz: int
    audio_capture_source_channels: int
    audio_capture_source_sample_format: str
    audio_capture_channel_select: str
    audio_capture_seconds: int
    audio_sample_rate_hz: int
    audio_channels: int
    vad_frame_ms: int
    vad_rms_threshold: int
    vad_preroll_ms: int
    vad_postroll_ms: int
    volume_control_name: str
    led_red_gpio_pin: int
    led_green_gpio_pin: int
    led_blue_gpio_pin: int
    led_default_color: str
    led_active_high: bool
    wake_word_enabled: bool
    wake_word_phrase: str
    wake_word_aliases: tuple[str, ...]
    wake_word_min_chars: int
    wake_word_max_edit_distance: int
    wake_word_playback_suppress_ms: int
    wake_word_noise_cooldown_ms: int
    wake_word_window_seconds: int
    wake_word_cooldown_ms: int
    wake_word_trailing_silence_ms: int
    wake_word_followup_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "EndpointConfig":
        token = os.environ.get("OPENCLAW_TOKEN") or _read_optional_text_file(
            os.environ.get("OPENCLAW_TOKEN_FILE")
        )
        raw_default_color = os.environ.get("ASSISTANT_LED_DEFAULT_COLOR", "red")
        led_default_color = normalize_led_color(raw_default_color) or "red"
        return cls(
            whisper_base_url=os.environ.get("WHISPER_BASE_URL", "http://127.0.0.1:8081"),
            openclaw_ws_url=os.environ.get("OPENCLAW_WS_URL", "ws://127.0.0.1:18789"),
            openclaw_token=token,
            openclaw_client_state_dir=os.environ.get(
                "OPENCLAW_CLIENT_STATE_DIR",
                "/tmp/pi-voice-terminal/openclaw-client",
            ),
            openclaw_chat_timeout_ms=max(1000, _read_int_env("OPENCLAW_CHAT_TIMEOUT_MS", 18000)),
            openclaw_idle_after_content_ms=max(
                100, _read_int_env("OPENCLAW_IDLE_AFTER_CONTENT_MS", 600)
            ),
            piper_base_url=os.environ.get("PIPER_BASE_URL", "http://127.0.0.1:5000"),
            assistant_log_dir=os.environ.get("ASSISTANT_LOG_DIR", "/tmp/pi-voice-terminal"),
            playback_enabled=_read_bool_env("ASSISTANT_PLAYBACK_ENABLED", True),
            audio_capture_device=os.environ.get("AUDIO_CAPTURE_DEVICE", "default"),
            audio_playback_device=os.environ.get("AUDIO_PLAYBACK_DEVICE", "default"),
            audio_capture_source_sample_rate_hz=_read_int_env(
                "AUDIO_CAPTURE_SOURCE_SAMPLE_RATE_HZ",
                _read_int_env("AUDIO_SAMPLE_RATE_HZ", 16000),
            ),
            audio_capture_source_channels=_read_int_env(
                "AUDIO_CAPTURE_SOURCE_CHANNELS",
                _read_int_env("AUDIO_CHANNELS", 1),
            ),
            audio_capture_source_sample_format=os.environ.get(
                "AUDIO_CAPTURE_SOURCE_SAMPLE_FORMAT",
                "S16_LE",
            ),
            audio_capture_channel_select=_normalize_channel_select(
                os.environ.get("AUDIO_CAPTURE_CHANNEL_SELECT", "left")
            ),
            audio_capture_seconds=_read_int_env("AUDIO_CAPTURE_SECONDS", 6),
            audio_sample_rate_hz=_read_int_env("AUDIO_SAMPLE_RATE_HZ", 16000),
            audio_channels=_read_int_env("AUDIO_CHANNELS", 1),
            vad_frame_ms=_read_int_env("VAD_FRAME_MS", 32),
            vad_rms_threshold=_read_int_env("VAD_RMS_THRESHOLD", 450),
            vad_preroll_ms=_read_int_env("VAD_PREROLL_MS", 160),
            vad_postroll_ms=_read_int_env("VAD_POSTROLL_MS", 240),
            volume_control_name=os.environ.get("ASSISTANT_VOLUME_CONTROL", "Master"),
            led_red_gpio_pin=_read_int_env(
                "ASSISTANT_LED_RED_GPIO_PIN",
                _read_int_env("ASSISTANT_LED_GPIO_PIN", 17),
            ),
            led_green_gpio_pin=_read_int_env("ASSISTANT_LED_GREEN_GPIO_PIN", 27),
            led_blue_gpio_pin=_read_int_env("ASSISTANT_LED_BLUE_GPIO_PIN", 22),
            led_default_color=led_default_color,
            led_active_high=_read_bool_env("ASSISTANT_LED_ACTIVE_HIGH", True),
            wake_word_enabled=_read_bool_env("ASSISTANT_WAKE_WORD_ENABLED", False),
            wake_word_phrase=os.environ.get("ASSISTANT_WAKE_WORD_PHRASE", "小派你好").strip()
            or "小派你好",
            wake_word_aliases=_read_csv_env("ASSISTANT_WAKE_WORD_ALIASES"),
            wake_word_min_chars=_read_int_env("ASSISTANT_WAKE_WORD_MIN_CHARS", 1),
            wake_word_max_edit_distance=max(
                0, _read_int_env("ASSISTANT_WAKE_WORD_MAX_EDIT_DISTANCE", 0)
            ),
            wake_word_playback_suppress_ms=max(
                0, _read_int_env("ASSISTANT_WAKE_WORD_PLAYBACK_SUPPRESS_MS", 2000)
            ),
            wake_word_noise_cooldown_ms=max(
                0, _read_int_env("ASSISTANT_WAKE_WORD_NOISE_COOLDOWN_MS", 2500)
            ),
            wake_word_window_seconds=_read_int_env("ASSISTANT_WAKE_WORD_WINDOW_SECONDS", 3),
            wake_word_cooldown_ms=_read_int_env("ASSISTANT_WAKE_WORD_COOLDOWN_MS", 2000),
            wake_word_trailing_silence_ms=_read_int_env(
                "ASSISTANT_WAKE_WORD_TRAILING_SILENCE_MS", 1500
            ),
            wake_word_followup_timeout_seconds=_read_int_env(
                "ASSISTANT_WAKE_WORD_FOLLOWUP_TIMEOUT_SECONDS", 8
            ),
        )
