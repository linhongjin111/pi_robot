from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

SUPPORTED_FACE_EXPRESSIONS = (
    "neutral",
    "listening",
    "thinking",
    "speaking",
    "happy",
    "sad",
    "surprised",
    "error",
)

SUPPORTED_CUSTOM_FACE_EYES = ("dot", "round", "sleepy", "wink", "heart", "sparkle", "angry")
SUPPORTED_CUSTOM_FACE_MOUTHS = ("flat", "smile", "omega", "open", "sad", "surprised")
SUPPORTED_CUSTOM_FACE_EYEBROWS = ("none", "raised", "angry", "worried")
SUPPORTED_CUSTOM_FACE_DECORATIONS = ("none", "tears", "sweat", "music_note")
SUPPORTED_CUSTOM_FACE_ANIMATIONS = ("none", "blink", "bounce", "talk", "pulse")


_EXPRESSION_ALIASES = {
    "default": "neutral",
    "idle": "neutral",
    "normal": "neutral",
    "listen": "listening",
    "hearing": "listening",
    "think": "thinking",
    "loading": "thinking",
    "talking": "speaking",
    "speak": "speaking",
    "smile": "happy",
    "joy": "happy",
    "angry": "error",
    "failed": "error",
    "failure": "error",
    "惊讶": "surprised",
    "开心": "happy",
    "高兴": "happy",
    "伤心": "sad",
    "难过": "sad",
    "思考": "thinking",
    "说话": "speaking",
    "聆听": "listening",
    "听": "listening",
    "错误": "error",
    "中性": "neutral",
}


def normalize_face_expression(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if normalized in SUPPORTED_FACE_EXPRESSIONS:
        return normalized
    return _EXPRESSION_ALIASES.get(normalized)


@dataclass(frozen=True)
class CustomFaceSpec:
    eyes: str = "round"
    mouth: str = "smile"
    eyebrows: str = "none"
    cheeks: bool = False
    decoration: str = "none"
    animation: str = "none"

    @classmethod
    def from_mapping(cls, value: object) -> "CustomFaceSpec | None":
        if not isinstance(value, dict):
            return None
        eyes = _enum_value(value.get("eyes", "round"), SUPPORTED_CUSTOM_FACE_EYES)
        mouth = _enum_value(value.get("mouth", "smile"), SUPPORTED_CUSTOM_FACE_MOUTHS)
        eyebrows = _enum_value(value.get("eyebrows", "none"), SUPPORTED_CUSTOM_FACE_EYEBROWS)
        decoration = _enum_value(
            value.get("decoration", "none"),
            SUPPORTED_CUSTOM_FACE_DECORATIONS,
        )
        animation = _enum_value(value.get("animation", "none"), SUPPORTED_CUSTOM_FACE_ANIMATIONS)
        if None in {eyes, mouth, eyebrows, decoration, animation}:
            return None
        return cls(
            eyes=eyes or "round",
            mouth=mouth or "smile",
            eyebrows=eyebrows or "none",
            cheeks=bool(value.get("cheeks", False)),
            decoration=decoration or "none",
            animation=animation or "none",
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_custom_face_spec(value: object) -> CustomFaceSpec | None:
    if isinstance(value, CustomFaceSpec):
        return value
    return CustomFaceSpec.from_mapping(value)


def _enum_value(value: object, allowed: tuple[str, ...]) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized if normalized in allowed else None


@dataclass
class FaceExpressionRuntime:
    expression: str = "neutral"
    base_expression: str = "neutral"
    assistant_state: str = "IDLE"
    override_expression: str | None = None
    override_until_ms: int = 0
    speaking: bool = False

    def apply_assistant_state(self, state_to: str) -> str:
        state = (state_to or "").strip().upper()
        if state:
            self.assistant_state = state
        if state == "IDLE":
            self.base_expression = "neutral"
        elif state == "LISTENING":
            self.base_expression = "listening"
        elif state in {"ENDPOINTING", "ASR_RUNNING", "THINKING"}:
            self.base_expression = "thinking"
        elif state == "SPEAKING":
            self.base_expression = "speaking"
        self._refresh_expression(now_ms=0)
        return self.expression

    def apply_playback_state(self, state: str) -> str:
        normalized = (state or "").strip().lower()
        if normalized in {"playing", "chunk_playing"}:
            self.speaking = True
            self.base_expression = "speaking"
        elif normalized in {"failed"}:
            self.speaking = False
            self.base_expression = "error"
        elif normalized in {"interrupted"}:
            self.speaking = False
            self.base_expression = "surprised"
        elif normalized in {"completed"}:
            self.speaking = False
            self.base_expression = _expression_for_assistant_state(self.assistant_state)
        self._refresh_expression(now_ms=0)
        return self.expression

    def apply_wake_event(self, *, now_ms: int = 0, duration_ms: int = 800) -> str:
        self.override_expression = "surprised"
        self.override_until_ms = now_ms + max(0, duration_ms)
        self._refresh_expression(now_ms=now_ms)
        return self.expression

    def apply_action_result(self, *, ok: bool) -> str:
        self.base_expression = "happy" if ok else "error"
        self._refresh_expression(now_ms=0)
        return self.expression

    def set_override(self, expression: str, *, now_ms: int, duration_ms: int) -> str:
        normalized = normalize_face_expression(expression)
        if normalized is None:
            raise ValueError(f"unsupported face expression: {expression}")
        self.override_expression = normalized
        self.override_until_ms = now_ms + max(0, duration_ms)
        self._refresh_expression(now_ms=now_ms)
        return self.expression

    def tick(self, *, now_ms: int) -> str:
        self._refresh_expression(now_ms=now_ms)
        return self.expression

    def _refresh_expression(self, *, now_ms: int) -> None:
        if (
            self.override_expression is not None
            and (self.override_until_ms <= 0 or now_ms <= self.override_until_ms)
        ):
            self.expression = self.override_expression
            return
        self.override_expression = None
        self.override_until_ms = 0
        self.expression = self.base_expression


def _expression_for_assistant_state(state: str) -> str:
    normalized = (state or "").strip().upper()
    if normalized == "LISTENING":
        return "listening"
    if normalized in {"ENDPOINTING", "ASR_RUNNING", "THINKING"}:
        return "thinking"
    if normalized == "SPEAKING":
        return "speaking"
    return "neutral"
