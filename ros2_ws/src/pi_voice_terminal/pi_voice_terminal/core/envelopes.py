from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from time import time
from typing import Any

from .contracts import DialogReply, SkillAction, SkillReceipt
from .conversation import sanitize_context_messages


def now_ms() -> int:
    return int(time() * 1000)


def _parse_actions(items: list[dict[str, Any]] | None) -> list[SkillAction]:
    if not items:
        return []
    actions: list[SkillAction] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        actions.append(
            SkillAction(
                name=str(item.get("name", "")).strip(),
                arguments=item.get("arguments", {}) if isinstance(item.get("arguments"), dict) else {},
            )
        )
    return actions


def _parse_receipts(items: list[dict[str, Any]] | None) -> list[SkillReceipt]:
    if not items:
        return []
    receipts: list[SkillReceipt] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        receipts.append(
            SkillReceipt(
                ok=bool(item.get("ok")),
                name=str(item.get("name", "")),
                latency_ms=int(item.get("latency_ms", 0)),
                message=str(item.get("message", "")),
            )
        )
    return receipts


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class JsonEnvelope:
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


@dataclass(frozen=True)
class AudioCaptureEnvelope(JsonEnvelope):
    session_id: str
    file_path: str
    created_at_ms: int
    session_started_at_ms: int
    duration_ms: int
    sample_rate_hz: int = 16000
    channels: int = 1
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "AudioCaptureEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class CaptureRequestEnvelope(JsonEnvelope):
    session_id: str
    created_at_ms: int
    session_started_at_ms: int
    trigger: str
    language: str = "auto"
    prebuffer_source_file: str | None = None
    interrupt_playback: bool = False
    wake_ack_text: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "CaptureRequestEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class AudioSegmentEnvelope(JsonEnvelope):
    session_id: str
    file_path: str
    created_at_ms: int
    session_started_at_ms: int
    language: str = "auto"
    sample_rate_hz: int = 16000
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "AudioSegmentEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class AsrTextEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    latency_ms: int
    source_file: str
    language: str | None = None
    error: str | None = None
    trigger: str = "manual"
    wake_phrase: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "AsrTextEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class DialogRequestEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    route_type: str
    gateway_message: str
    idle_after_content_ms: int
    trigger: str = "manual"
    language: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1
    context_messages: list[dict[str, str]] = field(default_factory=list)
    allow_tools: bool = True

    @classmethod
    def from_json(cls, raw: str) -> "DialogRequestEnvelope":
        data = json.loads(raw)
        return cls(
            session_id=data["session_id"],
            text=str(data.get("text", "")),
            created_at_ms=int(data["created_at_ms"]),
            session_started_at_ms=int(data["session_started_at_ms"]),
            route_type=str(data.get("route_type", "")),
            gateway_message=str(data.get("gateway_message", "")),
            idle_after_content_ms=int(data.get("idle_after_content_ms", 0)),
            trigger=str(data.get("trigger", "manual")),
            language=data.get("language"),
            conversation_id=data.get("conversation_id"),
            turn_index=int(data.get("turn_index", 1)),
            context_messages=sanitize_context_messages(data.get("context_messages")),
            allow_tools=bool(data.get("allow_tools", True)),
        )


@dataclass(frozen=True)
class DialogChunkEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    chunk_index: int
    is_final_chunk: bool = False
    run_id: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "DialogChunkEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class DialogReplyEnvelope(JsonEnvelope):
    session_id: str
    reply_text: str
    created_at_ms: int
    session_started_at_ms: int
    latency_ms: int
    actions: list[dict[str, Any]] = field(default_factory=list)
    run_id: str | None = None
    provider: str | None = None
    fallback_reason: str | None = None
    error: str | None = None
    error_code: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "DialogReplyEnvelope":
        data = json.loads(raw)
        actions = data.get("actions", [])
        return cls(
            session_id=data["session_id"],
            reply_text=data.get("reply_text", ""),
            created_at_ms=int(data["created_at_ms"]),
            session_started_at_ms=int(data["session_started_at_ms"]),
            latency_ms=int(data["latency_ms"]),
            actions=actions if isinstance(actions, list) else [],
            run_id=data.get("run_id"),
            provider=data.get("provider"),
            fallback_reason=data.get("fallback_reason"),
            error=data.get("error"),
            error_code=data.get("error_code"),
            conversation_id=data.get("conversation_id"),
            turn_index=int(data.get("turn_index", 1)),
        )

    def to_dialog_reply(self) -> DialogReply:
        return DialogReply(
            reply_text=self.reply_text,
            actions=_parse_actions(self.actions),
            session_id=self.session_id,
        )


@dataclass(frozen=True)
class ToolCallEnvelope(JsonEnvelope):
    session_id: str
    created_at_ms: int
    session_started_at_ms: int
    actions: list[dict[str, Any]] = field(default_factory=list)
    source: str = "session_orchestrator"

    @classmethod
    def from_json(cls, raw: str) -> "ToolCallEnvelope":
        data = json.loads(raw)
        actions = data.get("actions", [])
        return cls(
            session_id=data["session_id"],
            created_at_ms=int(data["created_at_ms"]),
            session_started_at_ms=int(data["session_started_at_ms"]),
            actions=actions if isinstance(actions, list) else [],
            source=str(data.get("source", "session_orchestrator")),
        )

    def parsed_actions(self) -> list[SkillAction]:
        return _parse_actions(self.actions)


@dataclass(frozen=True)
class ActionResultEnvelope(JsonEnvelope):
    session_id: str
    created_at_ms: int
    session_started_at_ms: int
    latency_ms: int
    receipts: list[dict[str, Any]] = field(default_factory=list)
    ok: bool = True
    error: str | None = None
    source: str = "session_orchestrator"

    @classmethod
    def from_json(cls, raw: str) -> "ActionResultEnvelope":
        data = json.loads(raw)
        receipts = data.get("receipts", [])
        return cls(
            session_id=data["session_id"],
            created_at_ms=int(data["created_at_ms"]),
            session_started_at_ms=int(data["session_started_at_ms"]),
            latency_ms=int(data["latency_ms"]),
            receipts=receipts if isinstance(receipts, list) else [],
            ok=bool(data.get("ok", True)),
            error=data.get("error"),
            source=str(data.get("source", "session_orchestrator")),
        )

    def parsed_receipts(self) -> list[SkillReceipt]:
        return _parse_receipts(self.receipts)


@dataclass(frozen=True)
class DisplayCommandEnvelope(JsonEnvelope):
    session_id: str
    expression: str
    created_at_ms: int
    duration_ms: int = 2000
    mode: str = "preset"
    face: dict[str, Any] | None = None
    source: str = "tool_hub"
    reason: str | None = None

    @classmethod
    def from_json(cls, raw: str) -> "DisplayCommandEnvelope":
        data = json.loads(raw)
        return cls(
            session_id=str(data.get("session_id", "")),
            expression=str(data.get("expression", "")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            duration_ms=int(data.get("duration_ms", 2000)),
            mode=str(data.get("mode", "preset")),
            face=data.get("face") if isinstance(data.get("face"), dict) else None,
            source=str(data.get("source", "tool_hub")),
            reason=str(data.get("reason")) if isinstance(data.get("reason"), str) else None,
        )


@dataclass(frozen=True)
class TtsRequestEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    voice: str | None = None
    is_final_chunk: bool = True
    audio_path: str | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "TtsRequestEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class PlaybackStateEnvelope(JsonEnvelope):
    session_id: str
    state: str
    created_at_ms: int
    session_started_at_ms: int
    latency_ms: int
    audio_path: str | None = None
    error: str | None = None
    provider: str | None = None
    text_chars: int = 0
    sample_rate_hz: int | None = None
    chunk_sequence: int | None = None
    conversation_id: str | None = None
    turn_index: int = 1

    @classmethod
    def from_json(cls, raw: str) -> "PlaybackStateEnvelope":
        data = json.loads(raw)
        return cls(
            session_id=data["session_id"],
            state=data["state"],
            created_at_ms=int(data["created_at_ms"]),
            session_started_at_ms=int(data["session_started_at_ms"]),
            latency_ms=int(data["latency_ms"]),
            audio_path=data.get("audio_path"),
            error=data.get("error"),
            provider=data.get("provider"),
            text_chars=int(data.get("text_chars", 0)),
            sample_rate_hz=(
                int(data["sample_rate_hz"]) if data.get("sample_rate_hz") is not None else None
            ),
            chunk_sequence=(
                int(data["chunk_sequence"]) if data.get("chunk_sequence") is not None else None
            ),
            conversation_id=data.get("conversation_id"),
            turn_index=int(data.get("turn_index", 1)),
        )


@dataclass(frozen=True)
class AssistantStateEnvelope(JsonEnvelope):
    session_id: str | None
    state_from: str
    state_to: str
    reason: str
    created_at_ms: int
    payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_transition(
        cls, *, session_id: str | None, state_from: str, state_to: str, reason: str, payload: dict[str, Any]
    ) -> "AssistantStateEnvelope":
        return cls(
            session_id=session_id,
            state_from=state_from,
            state_to=state_to,
            reason=reason,
            created_at_ms=now_ms(),
            payload=payload,
        )

    @classmethod
    def from_json(cls, raw: str) -> "AssistantStateEnvelope":
        data = json.loads(raw)
        return cls(
            session_id=data.get("session_id"),
            state_from=str(data.get("state_from", "")),
            state_to=str(data.get("state_to", "")),
            reason=str(data.get("reason", "")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            payload=data.get("payload", {}) if isinstance(data.get("payload"), dict) else {},
        )


@dataclass(frozen=True)
class TrackingCommandEnvelope(JsonEnvelope):
    command: str
    created_at_ms: int
    request_id: str = ""
    session_id: str = ""
    target_label: str | None = None
    reason: str | None = None
    count: int = 1
    source: str = "tool_hub"

    @classmethod
    def from_json(cls, raw: str) -> "TrackingCommandEnvelope":
        data = json.loads(raw)
        return cls(
            command=str(data.get("command", "")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            request_id=str(data.get("request_id", "")),
            session_id=str(data.get("session_id", "")),
            target_label=(
                str(data.get("target_label"))
                if isinstance(data.get("target_label"), str)
                else None
            ),
            reason=str(data.get("reason")) if isinstance(data.get("reason"), str) else None,
            count=int(data.get("count", 1)),
            source=str(data.get("source", "tool_hub")),
        )


@dataclass(frozen=True)
class VisionDetectionEnvelope(JsonEnvelope):
    frame_id: int
    created_at_ms: int
    frame_captured_at_ms: int
    frame_width: int
    frame_height: int
    inference_latency_ms: int
    detections: list[dict[str, Any]] = field(default_factory=list)
    source: str = "camera_vision_node"

    @classmethod
    def from_json(cls, raw: str) -> "VisionDetectionEnvelope":
        data = json.loads(raw)
        detections = data.get("detections", [])
        return cls(
            frame_id=int(data.get("frame_id", 0)),
            created_at_ms=int(data.get("created_at_ms", 0)),
            frame_captured_at_ms=int(data.get("frame_captured_at_ms", 0)),
            frame_width=int(data.get("frame_width", 0)),
            frame_height=int(data.get("frame_height", 0)),
            inference_latency_ms=int(data.get("inference_latency_ms", 0)),
            detections=detections if isinstance(detections, list) else [],
            source=str(data.get("source", "camera_vision_node")),
        )


@dataclass(frozen=True)
class VisionSnapshotEnvelope(JsonEnvelope):
    created_at_ms: int
    file_path: str
    labels: list[str] = field(default_factory=list)
    request_id: str = ""
    session_id: str = ""
    reason: str | None = None
    ok: bool = True
    error: str | None = None

    @classmethod
    def from_json(cls, raw: str) -> "VisionSnapshotEnvelope":
        data = json.loads(raw)
        labels = data.get("labels", [])
        normalized_labels = [str(item) for item in labels] if isinstance(labels, list) else []
        return cls(
            created_at_ms=int(data.get("created_at_ms", 0)),
            file_path=str(data.get("file_path", "")),
            labels=normalized_labels,
            request_id=str(data.get("request_id", "")),
            session_id=str(data.get("session_id", "")),
            reason=str(data.get("reason")) if isinstance(data.get("reason"), str) else None,
            ok=bool(data.get("ok", True)),
            error=str(data.get("error")) if isinstance(data.get("error"), str) else None,
        )


@dataclass(frozen=True)
class TrackingStateEnvelope(JsonEnvelope):
    created_at_ms: int
    enabled: bool
    tracking_active: bool
    target_label: str | None = None
    pan_angle: float = 0.0
    tilt_angle: float = 0.0
    stable_target_frames: int = 0
    missed_frames: int = 0
    servos_attached: bool = False
    last_detection_label: str | None = None
    last_seen_at_ms: int | None = None
    last_snapshot_path: str | None = None
    error: str | None = None
    message: str = ""

    @classmethod
    def from_json(cls, raw: str) -> "TrackingStateEnvelope":
        data = json.loads(raw)
        return cls(
            created_at_ms=int(data.get("created_at_ms", 0)),
            enabled=bool(data.get("enabled", False)),
            tracking_active=bool(data.get("tracking_active", False)),
            target_label=(
                str(data.get("target_label"))
                if isinstance(data.get("target_label"), str)
                else None
            ),
            pan_angle=float(data.get("pan_angle", 0.0)),
            tilt_angle=float(data.get("tilt_angle", 0.0)),
            stable_target_frames=int(data.get("stable_target_frames", 0)),
            missed_frames=int(data.get("missed_frames", 0)),
            servos_attached=bool(data.get("servos_attached", False)),
            last_detection_label=(
                str(data.get("last_detection_label"))
                if isinstance(data.get("last_detection_label"), str)
                else None
            ),
            last_seen_at_ms=(
                int(data.get("last_seen_at_ms"))
                if isinstance(data.get("last_seen_at_ms"), int)
                else None
            ),
            last_snapshot_path=(
                str(data.get("last_snapshot_path"))
                if isinstance(data.get("last_snapshot_path"), str)
                else None
            ),
            error=str(data.get("error")) if isinstance(data.get("error"), str) else None,
            message=str(data.get("message", "")),
        )


@dataclass(frozen=True)
class FocusCommandEnvelope(JsonEnvelope):
    command: str
    created_at_ms: int
    session_id: str = ""
    focus_session_id: str = ""
    duration_minutes: int | None = None
    mode: str = "deep_work"
    source: str = "tool_hub"

    @classmethod
    def from_json(cls, raw: str) -> "FocusCommandEnvelope":
        data = json.loads(raw)
        raw_duration = data.get("duration_minutes")
        return cls(
            command=str(data.get("command", "")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            session_id=str(data.get("session_id", "")),
            focus_session_id=str(data.get("focus_session_id", "")),
            duration_minutes=int(raw_duration) if isinstance(raw_duration, int) else None,
            mode=str(data.get("mode", "deep_work")),
            source=str(data.get("source", "tool_hub")),
        )


@dataclass(frozen=True)
class FocusObservationEnvelope(JsonEnvelope):
    created_at_ms: int
    person_present: bool
    phone_present: bool
    person_distance_cm: float | None = None
    phone_distance_cm: float | None = None
    snapshot_path: str | None = None
    confidence: float = 1.0
    source: str = "focus_sensor_node"

    @classmethod
    def from_json(cls, raw: str) -> "FocusObservationEnvelope":
        data = json.loads(raw)
        person_distance = data.get("person_distance_cm")
        phone_distance = data.get("phone_distance_cm")
        return cls(
            created_at_ms=int(data.get("created_at_ms", 0)),
            person_present=bool(data.get("person_present", False)),
            phone_present=bool(data.get("phone_present", False)),
            person_distance_cm=(
                float(person_distance) if isinstance(person_distance, int | float) else None
            ),
            phone_distance_cm=(
                float(phone_distance) if isinstance(phone_distance, int | float) else None
            ),
            snapshot_path=(
                str(data.get("snapshot_path")) if isinstance(data.get("snapshot_path"), str) else None
            ),
            confidence=float(data.get("confidence", 1.0)),
            source=str(data.get("source", "focus_sensor_node")),
        )


@dataclass(frozen=True)
class FocusStateEnvelope(JsonEnvelope):
    focus_session_id: str
    state: str
    created_at_ms: int
    target_minutes: int = 0
    elapsed_seconds: int = 0
    effective_seconds: int = 0
    remaining_seconds: int = 0
    person_present: bool = False
    phone_present: bool = False
    away_count: int = 0
    phone_missing_count: int = 0
    unstable_count: int = 0
    last_snapshot_path: str | None = None
    message: str = ""

    @classmethod
    def from_json(cls, raw: str) -> "FocusStateEnvelope":
        data = json.loads(raw)
        return cls(
            focus_session_id=str(data.get("focus_session_id", "")),
            state=str(data.get("state", "idle")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            target_minutes=int(data.get("target_minutes", 0)),
            elapsed_seconds=int(data.get("elapsed_seconds", 0)),
            effective_seconds=int(data.get("effective_seconds", 0)),
            remaining_seconds=int(data.get("remaining_seconds", 0)),
            person_present=bool(data.get("person_present", False)),
            phone_present=bool(data.get("phone_present", False)),
            away_count=int(data.get("away_count", 0)),
            phone_missing_count=int(data.get("phone_missing_count", 0)),
            unstable_count=int(data.get("unstable_count", 0)),
            last_snapshot_path=(
                str(data.get("last_snapshot_path"))
                if isinstance(data.get("last_snapshot_path"), str)
                else None
            ),
            message=str(data.get("message", "")),
        )


@dataclass(frozen=True)
class FocusEventEnvelope(JsonEnvelope):
    focus_session_id: str
    event_type: str
    severity: str
    message: str
    created_at_ms: int
    snapshot_path: str | None = None
    source: str = "focus_guardian_node"
    score: int | None = None
    started_at_ms: int | None = None
    ended_at_ms: int | None = None
    target_minutes: int = 0
    effective_seconds: int = 0
    away_count: int = 0
    unstable_count: int = 0
    phone_missing_count: int = 0

    @classmethod
    def from_json(cls, raw: str) -> "FocusEventEnvelope":
        data = json.loads(raw)
        return cls(
            focus_session_id=str(data.get("focus_session_id", "")),
            event_type=str(data.get("event_type", "")),
            severity=str(data.get("severity", "info")),
            message=str(data.get("message", "")),
            created_at_ms=int(data.get("created_at_ms", 0)),
            snapshot_path=(
                str(data.get("snapshot_path")) if isinstance(data.get("snapshot_path"), str) else None
            ),
            source=str(data.get("source", "focus_guardian_node")),
            score=_optional_int(data.get("score")),
            started_at_ms=_optional_int(data.get("started_at_ms")),
            ended_at_ms=_optional_int(data.get("ended_at_ms")),
            target_minutes=int(data.get("target_minutes", 0)),
            effective_seconds=int(data.get("effective_seconds", 0)),
            away_count=int(data.get("away_count", 0)),
            unstable_count=int(data.get("unstable_count", 0)),
            phone_missing_count=int(data.get("phone_missing_count", 0)),
        )
