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


def _read_int_env_auto(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw, 0)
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


def _read_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _read_camera_rotate_env(name: str, default: int) -> int:
    value = _read_int_env(name, default)
    normalized = value % 360
    if normalized in {0, 90, 180, 270}:
        return normalized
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
    assistant_device_name: str
    assistant_device_version: str
    assistant_runtime_mode: str
    assistant_wake_word_engine: str
    wake_word_model_dir: str
    wake_word_keywords_file: str
    wake_word_sherpa_provider: str
    wake_word_sherpa_num_threads: int
    wake_word_sherpa_keywords_score: float
    wake_word_sherpa_keywords_threshold: float
    wake_word_sherpa_max_active_paths: int
    wake_word_sherpa_num_trailing_blanks: int
    wake_word_template_dir: str
    wake_word_kws_threshold: float
    wake_word_kws_bootstrap_limit: int
    asr_provider: str
    whisper_base_url: str
    qwen_asr_base_url: str
    qwen_asr_api_key: str | None
    qwen_asr_model: str
    qwen_asr_prompt: str
    qwen_asr_timeout_s: float
    grok2api_base_url: str
    openai_http_base_url: str
    openclaw_ws_base_url: str
    grok2api_api_key: str | None
    grok2api_model: str
    openclaw_client_state_dir: str
    grok2api_chat_timeout_ms: int
    grok2api_idle_after_content_ms: int
    llm_provider_order: tuple[str, ...]
    llm_retry_attempts: int
    llm_circuit_breaker_threshold: int
    llm_circuit_breaker_cooldown_seconds: int
    llm_enable_mcp_connector: bool
    llm_enable_mqtt_connector: bool
    llm_enable_serial_rpc_connector: bool
    asr_require_streaming: bool
    streaming_tts_enabled: bool
    tts_provider: str
    qwen_tts_base_ws_url: str
    qwen_tts_api_key: str | None
    qwen_tts_model: str
    qwen_tts_voice: str
    qwen_tts_sample_rate_hz: int
    qwen_tts_audio_format: str
    qwen_tts_timeout_s: float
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
    assistant_vad_engine: str
    webrtc_vad_mode: int
    noise_suppression_enabled: bool
    noise_suppression_strength: float
    vad_frame_ms: int
    vad_rms_threshold: int
    vad_preroll_ms: int
    vad_postroll_ms: int
    vad_min_voice_ms: int
    vad_min_voice_ratio: float
    volume_control_name: str
    led_red_gpio_pin: int
    led_green_gpio_pin: int
    led_blue_gpio_pin: int
    led_default_color: str
    led_active_high: bool
    face_display_enabled: bool
    face_display_driver: str
    face_display_i2c_bus: int
    face_display_i2c_address: int
    face_display_width: int
    face_display_height: int
    face_display_brightness: int
    face_display_fps: int
    focus_enabled: bool
    focus_default_minutes: int
    focus_pomodoro_minutes: int
    focus_away_grace_seconds: int
    focus_phone_grace_seconds: int
    focus_recovery_seconds: int
    focus_person_distance_cm: float
    focus_phone_distance_cm: float
    focus_sensor_interval_ms: int
    focus_ultrasonic_trigger_gpio_pin: int
    focus_ultrasonic_echo_gpio_pin: int
    focus_camera_index: int
    focus_camera_width: int
    focus_camera_height: int
    focus_camera_fps: int
    camera_rotate_degrees: int
    focus_snapshot_interval_seconds: int
    focus_phone_roi: str
    focus_phone_roi_edge_threshold: float
    focus_tracking_target_label: str
    flowmate_sync_enabled: bool
    flowmate_base_url: str
    flowmate_device_token: str | None
    flowmate_device_id: str
    flowmate_user_id: int
    flowmate_timeout_seconds: float
    flowmate_pending_queue_path: str
    tracking_pan_gpio_pin: int
    tracking_tilt_gpio_pin: int
    tracking_use_pigpio: bool
    tracking_update_hz: int
    tracking_model_path: str
    tracking_labels_path: str
    tracking_face_model_path: str
    tracking_detection_threshold: float
    tracking_min_target_area_ratio: float
    tracking_pan_initial_angle: float
    tracking_tilt_initial_angle: float
    tracking_pan_kp: float
    tracking_tilt_kp: float
    tracking_pan_deadband_px: float
    tracking_tilt_deadband_px: float
    tracking_pan_max_step: float
    tracking_tilt_max_step: float
    tracking_stable_deadband_px: float
    tracking_stable_min_frames: int
    tracking_lost_grace_frames: int
    tracking_unstable_grace_frames: int
    tracking_stable_recovery_frames: int
    tracking_large_motion_step_degrees: float
    allowed_permission_scopes: tuple[str, ...]
    mcp_chat_enabled: bool
    mqtt_bridge_enabled: bool
    mqtt_broker_host: str
    mqtt_broker_port: int
    mqtt_username: str | None
    mqtt_password: str | None
    mqtt_request_topic: str
    mqtt_response_topic: str
    mqtt_keepalive_seconds: int
    serial_rpc_bridge_enabled: bool
    serial_rpc_port: str
    serial_rpc_baudrate: int
    serial_rpc_read_timeout_ms: int
    wake_word_enabled: bool
    wake_word_phrase: str
    wake_word_aliases: tuple[str, ...]
    wake_word_min_chars: int
    wake_word_max_edit_distance: int
    wake_word_playback_suppress_ms: int
    wake_word_noise_cooldown_ms: int
    wake_word_window_seconds: int
    wake_word_cooldown_ms: int
    wake_word_preroll_ms: int
    wake_word_handoff_ms: int
    wake_word_trailing_silence_ms: int
    wake_word_followup_timeout_seconds: int
    wake_word_ack_enabled: bool
    wake_word_ack_text: str
    wake_word_ack_audio_path: str
    barge_in_enabled: bool
    continuous_conversation_enabled: bool
    continuous_followup_timeout_seconds: int
    continuous_max_turns: int
    continuous_max_seconds: int
    continuous_no_speech_limit: int
    continuous_end_phrases: tuple[str, ...]
    llm_history_max_turns: int

    @classmethod
    def from_env(cls) -> "EndpointConfig":
        grok2api_api_key = (
            os.environ.get("OPENCLAW_TOKEN")
            or _read_optional_text_file(os.environ.get("OPENCLAW_TOKEN_FILE"))
            or os.environ.get("GROK2API_API_KEY")
            or _read_optional_text_file(os.environ.get("GROK2API_API_KEY_FILE"))
        )
        legacy_provider_url = (
            os.environ.get("GROK2API_BASE_URL")
            or os.environ.get("OPENCLAW_WS_URL")
            or "http://127.0.0.1:8000"
        ).strip()
        openai_http_base_url = (
            os.environ.get("OPENAI_HTTP_BASE_URL")
            or (
                legacy_provider_url
                if legacy_provider_url.startswith(("http://", "https://"))
                else ""
            )
        ).strip()
        openclaw_ws_base_url = (
            os.environ.get("OPENCLAW_WS_URL")
            or (
                legacy_provider_url
                if legacy_provider_url.startswith(("ws://", "wss://"))
                else ""
            )
        ).strip()
        raw_default_color = os.environ.get("ASSISTANT_LED_DEFAULT_COLOR", "red")
        led_default_color = normalize_led_color(raw_default_color) or "red"
        return cls(
            assistant_device_name=os.environ.get("ASSISTANT_DEVICE_NAME", "pi-voice-terminal"),
            assistant_device_version=os.environ.get("ASSISTANT_DEVICE_VERSION", "0.2.0"),
            assistant_runtime_mode=os.environ.get("ASSISTANT_RUNTIME_MODE", "unified_device"),
            assistant_wake_word_engine=os.environ.get(
                "ASSISTANT_WAKE_WORD_ENGINE",
                "auto",
            ),
            wake_word_model_dir=os.environ.get("ASSISTANT_WAKE_MODEL_DIR", "").strip(),
            wake_word_keywords_file=os.environ.get("ASSISTANT_WAKE_KEYWORDS_FILE", "").strip(),
            wake_word_sherpa_provider=os.environ.get("ASSISTANT_WAKE_SHERPA_PROVIDER", "cpu").strip()
            or "cpu",
            wake_word_sherpa_num_threads=max(
                1,
                _read_int_env("ASSISTANT_WAKE_SHERPA_NUM_THREADS", 2),
            ),
            wake_word_sherpa_keywords_score=max(
                0.1,
                _read_float_env("ASSISTANT_WAKE_SHERPA_KEYWORDS_SCORE", 1.5),
            ),
            wake_word_sherpa_keywords_threshold=max(
                0.05,
                min(
                    0.99,
                    _read_float_env("ASSISTANT_WAKE_SHERPA_KEYWORDS_THRESHOLD", 0.35),
                ),
            ),
            wake_word_sherpa_max_active_paths=max(
                1,
                _read_int_env("ASSISTANT_WAKE_SHERPA_MAX_ACTIVE_PATHS", 4),
            ),
            wake_word_sherpa_num_trailing_blanks=max(
                1,
                _read_int_env("ASSISTANT_WAKE_SHERPA_NUM_TRAILING_BLANKS", 1),
            ),
            wake_word_template_dir=os.environ.get(
                "ASSISTANT_WAKE_WORD_TEMPLATE_DIR",
                "",
            ).strip(),
            wake_word_kws_threshold=max(
                0.05,
                min(
                    0.99,
                    _read_float_env("ASSISTANT_WAKE_WORD_KWS_THRESHOLD", 0.72),
                ),
            ),
            wake_word_kws_bootstrap_limit=max(
                1,
                _read_int_env("ASSISTANT_WAKE_WORD_KWS_BOOTSTRAP_LIMIT", 5),
            ),
            asr_provider=os.environ.get("ASSISTANT_ASR_PROVIDER", "whisper").strip().lower()
            or "whisper",
            whisper_base_url=os.environ.get("WHISPER_BASE_URL", "http://127.0.0.1:8081"),
            qwen_asr_base_url=os.environ.get(
                "QWEN_ASR_BASE_URL",
                "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            ).strip(),
            qwen_asr_api_key=(
                os.environ.get("QWEN_ASR_API_KEY")
                or os.environ.get("DASHSCOPE_API_KEY")
                or _read_optional_text_file(os.environ.get("QWEN_ASR_API_KEY_FILE"))
            ),
            qwen_asr_model=os.environ.get("QWEN_ASR_MODEL", "qwen3-asr-flash").strip()
            or "qwen3-asr-flash",
            qwen_asr_prompt=os.environ.get(
                "QWEN_ASR_PROMPT",
                "这是树莓派语音助手的短中文对话和设备控制指令。请按实际听到的内容转写，不要补全未听清的专注或番茄钟指令。常见词包括：你好小派、打开绿色的灯、打开红色的灯、打开蓝色的灯。",
            ).strip(),
            qwen_asr_timeout_s=max(1.0, _read_float_env("QWEN_ASR_TIMEOUT_SECONDS", 45.0)),
            grok2api_base_url=legacy_provider_url,
            openai_http_base_url=openai_http_base_url,
            openclaw_ws_base_url=openclaw_ws_base_url,
            grok2api_api_key=grok2api_api_key,
            grok2api_model=os.environ.get("GROK2API_MODEL", "grok-4.20-beta"),
            openclaw_client_state_dir=os.environ.get(
                "OPENCLAW_CLIENT_STATE_DIR",
                "/tmp/pi-voice-terminal/openclaw-client",
            ),
            grok2api_chat_timeout_ms=max(
                1000,
                _read_int_env(
                    "GROK2API_CHAT_TIMEOUT_MS",
                    _read_int_env("OPENCLAW_CHAT_TIMEOUT_MS", 18000),
                ),
            ),
            grok2api_idle_after_content_ms=max(
                100,
                _read_int_env(
                    "GROK2API_IDLE_AFTER_CONTENT_MS",
                    _read_int_env("OPENCLAW_IDLE_AFTER_CONTENT_MS", 600),
                ),
            ),
            llm_provider_order=_read_csv_env("ASSISTANT_LLM_PROVIDER_ORDER")
            or ("openai_http", "openclaw_ws"),
            llm_retry_attempts=max(1, _read_int_env("ASSISTANT_LLM_RETRY_ATTEMPTS", 2)),
            llm_circuit_breaker_threshold=max(
                1,
                _read_int_env("ASSISTANT_LLM_CIRCUIT_BREAKER_THRESHOLD", 3),
            ),
            llm_circuit_breaker_cooldown_seconds=max(
                1,
                _read_int_env("ASSISTANT_LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS", 30),
            ),
            llm_enable_mcp_connector=_read_bool_env("ASSISTANT_LLM_ENABLE_MCP_CONNECTOR", False),
            llm_enable_mqtt_connector=_read_bool_env("ASSISTANT_LLM_ENABLE_MQTT_CONNECTOR", False),
            llm_enable_serial_rpc_connector=_read_bool_env(
                "ASSISTANT_LLM_ENABLE_SERIAL_RPC_CONNECTOR",
                False,
            ),
            asr_require_streaming=_read_bool_env("ASSISTANT_ASR_REQUIRE_STREAMING", True),
            streaming_tts_enabled=_read_bool_env("ASSISTANT_STREAMING_TTS_ENABLED", True),
            tts_provider=os.environ.get("ASSISTANT_TTS_PROVIDER", "qwen").strip().lower()
            or "qwen",
            qwen_tts_base_ws_url=os.environ.get(
                "QWEN_TTS_BASE_WS_URL",
                "wss://dashscope-intl.aliyuncs.com/api-ws/v1/inference",
            ).strip(),
            qwen_tts_api_key=(
                os.environ.get("QWEN_TTS_API_KEY")
                or os.environ.get("QWEN_ASR_API_KEY")
                or os.environ.get("DASHSCOPE_API_KEY")
                or _read_optional_text_file(os.environ.get("QWEN_TTS_API_KEY_FILE"))
                or _read_optional_text_file(os.environ.get("QWEN_ASR_API_KEY_FILE"))
            ),
            qwen_tts_model=os.environ.get("QWEN_TTS_MODEL", "cosyvoice-v3-flash").strip()
            or "cosyvoice-v3-flash",
            qwen_tts_voice=os.environ.get("QWEN_TTS_VOICE", "longanhuan").strip()
            or "longanhuan",
            qwen_tts_sample_rate_hz=max(8000, _read_int_env("QWEN_TTS_SAMPLE_RATE_HZ", 22050)),
            qwen_tts_audio_format=os.environ.get("QWEN_TTS_AUDIO_FORMAT", "pcm").strip().lower()
            or "pcm",
            qwen_tts_timeout_s=max(1.0, _read_float_env("QWEN_TTS_TIMEOUT_SECONDS", 45.0)),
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
            assistant_vad_engine=os.environ.get("ASSISTANT_VAD_ENGINE", "webrtc"),
            webrtc_vad_mode=max(0, min(3, _read_int_env("ASSISTANT_WEBRTC_VAD_MODE", 2))),
            noise_suppression_enabled=_read_bool_env(
                "ASSISTANT_NOISE_SUPPRESSION_ENABLED", True
            ),
            noise_suppression_strength=max(
                0.0,
                min(1.0, _read_float_env("ASSISTANT_NOISE_SUPPRESSION_STRENGTH", 0.65)),
            ),
            vad_frame_ms=_read_int_env("VAD_FRAME_MS", 20),
            vad_rms_threshold=_read_int_env("VAD_RMS_THRESHOLD", 450),
            vad_preroll_ms=_read_int_env("VAD_PREROLL_MS", 160),
            vad_postroll_ms=_read_int_env("VAD_POSTROLL_MS", 240),
            vad_min_voice_ms=max(0, _read_int_env("ASSISTANT_VAD_MIN_VOICE_MS", 300)),
            vad_min_voice_ratio=max(
                0.0,
                min(1.0, _read_float_env("ASSISTANT_VAD_MIN_VOICE_RATIO", 0.12)),
            ),
            volume_control_name=os.environ.get("ASSISTANT_VOLUME_CONTROL", "Master"),
            led_red_gpio_pin=_read_int_env(
                "ASSISTANT_LED_RED_GPIO_PIN",
                _read_int_env("ASSISTANT_LED_GPIO_PIN", 17),
            ),
            led_green_gpio_pin=_read_int_env("ASSISTANT_LED_GREEN_GPIO_PIN", 22),
            led_blue_gpio_pin=_read_int_env("ASSISTANT_LED_BLUE_GPIO_PIN", 27),
            led_default_color=led_default_color,
            led_active_high=_read_bool_env("ASSISTANT_LED_ACTIVE_HIGH", True),
            face_display_enabled=_read_bool_env("ASSISTANT_FACE_DISPLAY_ENABLED", False),
            face_display_driver=os.environ.get("ASSISTANT_FACE_DISPLAY_DRIVER", "ssd1306")
            .strip()
            .lower()
            or "ssd1306",
            face_display_i2c_bus=max(0, _read_int_env("ASSISTANT_FACE_DISPLAY_I2C_BUS", 1)),
            face_display_i2c_address=_read_int_env_auto("ASSISTANT_FACE_DISPLAY_I2C_ADDRESS", 0x3C),
            face_display_width=max(32, _read_int_env("ASSISTANT_FACE_DISPLAY_WIDTH", 128)),
            face_display_height=max(16, _read_int_env("ASSISTANT_FACE_DISPLAY_HEIGHT", 64)),
            face_display_brightness=max(
                0,
                min(255, _read_int_env("ASSISTANT_FACE_DISPLAY_BRIGHTNESS", 64)),
            ),
            face_display_fps=max(1, min(30, _read_int_env("ASSISTANT_FACE_DISPLAY_FPS", 12))),
            focus_enabled=_read_bool_env("ASSISTANT_FOCUS_ENABLED", True),
            focus_default_minutes=max(1, _read_int_env("ASSISTANT_FOCUS_DEFAULT_MINUTES", 45)),
            focus_pomodoro_minutes=max(1, _read_int_env("ASSISTANT_FOCUS_POMODORO_MINUTES", 25)),
            focus_away_grace_seconds=max(
                0, _read_int_env("ASSISTANT_FOCUS_AWAY_GRACE_SECONDS", 10)
            ),
            focus_phone_grace_seconds=max(
                0, _read_int_env("ASSISTANT_FOCUS_PHONE_GRACE_SECONDS", 5)
            ),
            focus_recovery_seconds=max(
                0, _read_int_env("ASSISTANT_FOCUS_RECOVERY_SECONDS", 5)
            ),
            focus_person_distance_cm=max(
                1.0, _read_float_env("ASSISTANT_FOCUS_PERSON_DISTANCE_CM", 80.0)
            ),
            focus_phone_distance_cm=max(
                1.0, _read_float_env("ASSISTANT_FOCUS_PHONE_DISTANCE_CM", 12.0)
            ),
            focus_sensor_interval_ms=max(
                100, _read_int_env("ASSISTANT_FOCUS_SENSOR_INTERVAL_MS", 500)
            ),
            focus_ultrasonic_trigger_gpio_pin=_read_int_env(
                "ASSISTANT_FOCUS_ULTRASONIC_TRIGGER_GPIO_PIN", 20
            ),
            focus_ultrasonic_echo_gpio_pin=_read_int_env(
                "ASSISTANT_FOCUS_ULTRASONIC_ECHO_GPIO_PIN", 21
            ),
            focus_camera_index=max(0, _read_int_env("ASSISTANT_FOCUS_CAMERA_INDEX", 0)),
            focus_camera_width=max(160, _read_int_env("ASSISTANT_FOCUS_CAMERA_WIDTH", 1280)),
            focus_camera_height=max(120, _read_int_env("ASSISTANT_FOCUS_CAMERA_HEIGHT", 720)),
            focus_camera_fps=max(1, _read_int_env("ASSISTANT_FOCUS_CAMERA_FPS", 30)),
            camera_rotate_degrees=_read_camera_rotate_env("ASSISTANT_CAMERA_ROTATE", 0),
            focus_snapshot_interval_seconds=max(
                1, _read_int_env("ASSISTANT_FOCUS_SNAPSHOT_INTERVAL_SECONDS", 30)
            ),
            focus_phone_roi=os.environ.get("ASSISTANT_FOCUS_PHONE_ROI", "0.62,0.58,0.32,0.34"),
            focus_phone_roi_edge_threshold=max(
                0.001,
                _read_float_env("ASSISTANT_FOCUS_PHONE_ROI_EDGE_THRESHOLD", 0.035),
            ),
            focus_tracking_target_label=os.environ.get(
                "ASSISTANT_FOCUS_TRACKING_TARGET_LABEL", "face"
            )
            .strip()
            .lower()
            or "face",
            flowmate_sync_enabled=_read_bool_env("FLOWMATE_SYNC_ENABLED", False),
            flowmate_base_url=os.environ.get("FLOWMATE_BASE_URL", "").strip().rstrip("/"),
            flowmate_device_token=(
                os.environ.get("FLOWMATE_DEVICE_TOKEN", "").strip()
                or _read_optional_text_file(os.environ.get("FLOWMATE_DEVICE_TOKEN_FILE"))
            ),
            flowmate_device_id=os.environ.get("FLOWMATE_DEVICE_ID", "pi-001").strip()
            or "pi-001",
            flowmate_user_id=max(1, _read_int_env("FLOWMATE_USER_ID", 1)),
            flowmate_timeout_seconds=max(
                0.1,
                _read_float_env("FLOWMATE_TIMEOUT_SECONDS", 5.0),
            ),
            flowmate_pending_queue_path=os.environ.get(
                "FLOWMATE_PENDING_QUEUE_PATH",
                os.path.join(
                    os.environ.get("ASSISTANT_LOG_DIR", "/tmp/pi-voice-terminal"),
                    "flowmate_sync_pending.jsonl",
                ),
            ),
            tracking_pan_gpio_pin=_read_int_env("ASSISTANT_TRACKING_PAN_GPIO_PIN", 12),
            tracking_tilt_gpio_pin=_read_int_env("ASSISTANT_TRACKING_TILT_GPIO_PIN", 23),
            tracking_use_pigpio=_read_bool_env("ASSISTANT_TRACKING_USE_PIGPIO", False),
            tracking_update_hz=max(1, _read_int_env("ASSISTANT_TRACKING_UPDATE_HZ", 10)),
            tracking_model_path=os.environ.get(
                "ASSISTANT_TRACKING_MODEL_PATH",
                "/models/tracking/detect.tflite",
            ),
            tracking_labels_path=os.environ.get(
                "ASSISTANT_TRACKING_LABELS_PATH",
                "/models/tracking/coco_labels.txt",
            ),
            tracking_face_model_path=os.environ.get(
                "ASSISTANT_TRACKING_FACE_MODEL_PATH",
                "/models/tracking/face_detection_yunet_2023mar.onnx",
            ),
            tracking_detection_threshold=max(
                0.05,
                min(0.99, _read_float_env("ASSISTANT_TRACKING_DETECTION_THRESHOLD", 0.5)),
            ),
            tracking_min_target_area_ratio=max(
                0.001,
                _read_float_env("ASSISTANT_TRACKING_MIN_TARGET_AREA_RATIO", 0.008),
            ),
            tracking_pan_initial_angle=_read_float_env(
                "ASSISTANT_TRACKING_PAN_INITIAL_ANGLE", 0.0
            ),
            tracking_tilt_initial_angle=_read_float_env(
                "ASSISTANT_TRACKING_TILT_INITIAL_ANGLE", -80.0
            ),
            tracking_pan_kp=_read_float_env("ASSISTANT_TRACKING_PAN_KP", -10.0),
            tracking_tilt_kp=_read_float_env("ASSISTANT_TRACKING_TILT_KP", -10.0),
            tracking_pan_deadband_px=max(
                0.0,
                _read_float_env("ASSISTANT_TRACKING_PAN_DEADBAND_PX", 55.0),
            ),
            tracking_tilt_deadband_px=max(
                0.0,
                _read_float_env("ASSISTANT_TRACKING_TILT_DEADBAND_PX", 45.0),
            ),
            tracking_pan_max_step=max(
                0.1,
                _read_float_env("ASSISTANT_TRACKING_PAN_MAX_STEP", 1.0),
            ),
            tracking_tilt_max_step=max(
                0.1,
                _read_float_env("ASSISTANT_TRACKING_TILT_MAX_STEP", 1.0),
            ),
            tracking_stable_deadband_px=max(
                1.0,
                _read_float_env("ASSISTANT_TRACKING_STABLE_DEADBAND_PX", 70.0),
            ),
            tracking_stable_min_frames=max(
                1,
                _read_int_env("ASSISTANT_TRACKING_STABLE_MIN_FRAMES", 3),
            ),
            tracking_lost_grace_frames=max(
                1,
                _read_int_env("ASSISTANT_TRACKING_LOST_GRACE_FRAMES", 10),
            ),
            tracking_unstable_grace_frames=max(
                1,
                _read_int_env("ASSISTANT_TRACKING_UNSTABLE_GRACE_FRAMES", 6),
            ),
            tracking_stable_recovery_frames=max(
                1,
                _read_int_env("ASSISTANT_TRACKING_STABLE_RECOVERY_FRAMES", 3),
            ),
            tracking_large_motion_step_degrees=max(
                0.1,
                _read_float_env("ASSISTANT_TRACKING_LARGE_MOTION_STEP_DEGREES", 0.8),
            ),
            allowed_permission_scopes=_read_csv_env("ASSISTANT_ALLOWED_PERMISSION_SCOPES")
            or ("*",),
            mcp_chat_enabled=_read_bool_env("ASSISTANT_MCP_CHAT_ENABLED", True),
            mqtt_bridge_enabled=_read_bool_env("ASSISTANT_MQTT_BRIDGE_ENABLED", False),
            mqtt_broker_host=os.environ.get("ASSISTANT_MQTT_BROKER_HOST", "").strip(),
            mqtt_broker_port=max(1, _read_int_env("ASSISTANT_MQTT_BROKER_PORT", 1883)),
            mqtt_username=os.environ.get("ASSISTANT_MQTT_USERNAME", "").strip() or None,
            mqtt_password=(
                os.environ.get("ASSISTANT_MQTT_PASSWORD")
                or _read_optional_text_file(os.environ.get("ASSISTANT_MQTT_PASSWORD_FILE"))
            ),
            mqtt_request_topic=os.environ.get(
                "ASSISTANT_MQTT_REQUEST_TOPIC",
                "assistant/chat/request",
            ).strip()
            or "assistant/chat/request",
            mqtt_response_topic=os.environ.get(
                "ASSISTANT_MQTT_RESPONSE_TOPIC",
                "assistant/chat/response",
            ).strip()
            or "assistant/chat/response",
            mqtt_keepalive_seconds=max(1, _read_int_env("ASSISTANT_MQTT_KEEPALIVE_SECONDS", 30)),
            serial_rpc_bridge_enabled=_read_bool_env("ASSISTANT_SERIAL_RPC_BRIDGE_ENABLED", False),
            serial_rpc_port=os.environ.get("ASSISTANT_SERIAL_RPC_PORT", "").strip(),
            serial_rpc_baudrate=max(1200, _read_int_env("ASSISTANT_SERIAL_RPC_BAUDRATE", 115200)),
            serial_rpc_read_timeout_ms=max(
                50,
                _read_int_env("ASSISTANT_SERIAL_RPC_READ_TIMEOUT_MS", 1000),
            ),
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
            wake_word_preroll_ms=max(
                0,
                _read_int_env("ASSISTANT_WAKE_PREROLL_MS", 800),
            ),
            wake_word_handoff_ms=max(
                0,
                _read_int_env("ASSISTANT_WAKE_HANDOFF_MS", 200),
            ),
            wake_word_trailing_silence_ms=_read_int_env(
                "ASSISTANT_WAKE_WORD_TRAILING_SILENCE_MS", 1500
            ),
            wake_word_followup_timeout_seconds=_read_int_env(
                "ASSISTANT_WAKE_WORD_FOLLOWUP_TIMEOUT_SECONDS", 8
            ),
            wake_word_ack_enabled=_read_bool_env("ASSISTANT_WAKE_ACK_ENABLED", True),
            wake_word_ack_text=os.environ.get("ASSISTANT_WAKE_ACK_TEXT", "我在，请讲").strip()
            or "我在，请讲",
            wake_word_ack_audio_path=os.environ.get("ASSISTANT_WAKE_ACK_AUDIO_PATH", "").strip(),
            barge_in_enabled=_read_bool_env("ASSISTANT_BARGE_IN_ENABLED", True),
            continuous_conversation_enabled=_read_bool_env(
                "ASSISTANT_CONTINUOUS_CONVERSATION_ENABLED",
                True,
            ),
            continuous_followup_timeout_seconds=max(
                1,
                _read_int_env("ASSISTANT_CONTINUOUS_FOLLOWUP_TIMEOUT_SECONDS", 6),
            ),
            continuous_max_turns=max(
                1,
                _read_int_env("ASSISTANT_CONTINUOUS_MAX_TURNS", 8),
            ),
            continuous_max_seconds=max(
                10,
                _read_int_env("ASSISTANT_CONTINUOUS_MAX_SECONDS", 180),
            ),
            continuous_no_speech_limit=max(
                1,
                _read_int_env("ASSISTANT_CONTINUOUS_NO_SPEECH_LIMIT", 2),
            ),
            continuous_end_phrases=_read_csv_env("ASSISTANT_CONTINUOUS_END_PHRASES")
            or ("先这样", "不用了", "结束对话", "不聊了", "再见", "拜拜", "可以了", "没事了"),
            llm_history_max_turns=max(0, _read_int_env("ASSISTANT_LLM_HISTORY_MAX_TURNS", 6)),
        )

    @property
    def openclaw_ws_url(self) -> str:
        return self.openclaw_ws_base_url or self.grok2api_base_url

    @property
    def openai_http_url(self) -> str:
        return self.openai_http_base_url or self.grok2api_base_url

    @property
    def openclaw_token(self) -> str | None:
        return self.grok2api_api_key

    @property
    def openclaw_chat_timeout_ms(self) -> int:
        return self.grok2api_chat_timeout_ms

    @property
    def openclaw_idle_after_content_ms(self) -> int:
        return self.grok2api_idle_after_content_ms
