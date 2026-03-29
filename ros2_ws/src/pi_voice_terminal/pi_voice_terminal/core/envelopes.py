from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from time import time
from typing import Any

from .contracts import DialogReply, SkillAction, SkillReceipt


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

    @classmethod
    def from_json(cls, raw: str) -> "DialogRequestEnvelope":
        data = json.loads(raw)
        return cls(**data)


@dataclass(frozen=True)
class DialogChunkEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    chunk_index: int
    is_final_chunk: bool = False
    run_id: str | None = None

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
        )

    def parsed_receipts(self) -> list[SkillReceipt]:
        return _parse_receipts(self.receipts)


@dataclass(frozen=True)
class TtsRequestEnvelope(JsonEnvelope):
    session_id: str
    text: str
    created_at_ms: int
    session_started_at_ms: int
    voice: str | None = None
    is_final_chunk: bool = True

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

    @classmethod
    def from_json(cls, raw: str) -> "PlaybackStateEnvelope":
        data = json.loads(raw)
        return cls(**data)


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
