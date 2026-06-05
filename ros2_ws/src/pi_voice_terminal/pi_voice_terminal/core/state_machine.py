from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from uuid import uuid4

from .contracts import DialogReply


class AssistantState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    ENDPOINTING = "ENDPOINTING"
    ASR_RUNNING = "ASR_RUNNING"
    THINKING = "THINKING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"


class SessionEventType(str, Enum):
    START_LISTENING = "START_LISTENING"
    START_FOLLOWUP_LISTENING = "START_FOLLOWUP_LISTENING"
    END_OF_SPEECH = "END_OF_SPEECH"
    START_ASR = "START_ASR"
    ASR_COMPLETE = "ASR_COMPLETE"
    DIALOG_READY = "DIALOG_READY"
    EXECUTION_COMPLETE = "EXECUTION_COMPLETE"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    PLAYBACK_COMPLETE = "PLAYBACK_COMPLETE"
    INTERRUPT = "INTERRUPT"
    TIMEOUT = "TIMEOUT"
    RESET = "RESET"


@dataclass(frozen=True)
class SessionEvent:
    kind: SessionEventType
    session_id: str | None = None
    payload: Any = None


@dataclass(frozen=True)
class TransitionResult:
    state_from: AssistantState
    state_to: AssistantState
    session_id: str | None
    reason: str
    payload: dict[str, Any] = field(default_factory=dict)


class InvalidTransitionError(RuntimeError):
    pass


class SessionStateMachine:
    def __init__(self) -> None:
        self._state = AssistantState.IDLE
        self._session_id: str | None = None

    @property
    def state(self) -> AssistantState:
        return self._state

    @property
    def session_id(self) -> str | None:
        return self._session_id

    def handle(self, event: SessionEvent) -> TransitionResult:
        if event.kind == SessionEventType.RESET:
            return self._transition(AssistantState.IDLE, None, "reset")

        if self._state == AssistantState.IDLE:
            if event.kind != SessionEventType.START_LISTENING:
                raise InvalidTransitionError(f"{self._state} cannot handle {event.kind}")
            new_session_id = event.session_id or uuid4().hex
            return self._transition(AssistantState.LISTENING, new_session_id, "start_listening")

        if self._state == AssistantState.SPEAKING and event.kind == SessionEventType.START_FOLLOWUP_LISTENING:
            new_session_id = event.session_id or uuid4().hex
            return self._transition(
                AssistantState.LISTENING,
                new_session_id,
                "start_followup_listening",
            )

        self._ensure_session(event)

        if self._state == AssistantState.LISTENING and event.kind == SessionEventType.END_OF_SPEECH:
            return self._transition(AssistantState.ENDPOINTING, self._session_id, "end_of_speech")

        if self._state == AssistantState.ENDPOINTING and event.kind == SessionEventType.START_ASR:
            return self._transition(AssistantState.ASR_RUNNING, self._session_id, "start_asr")

        if self._state == AssistantState.ASR_RUNNING and event.kind == SessionEventType.ASR_COMPLETE:
            return self._transition(AssistantState.THINKING, self._session_id, "asr_complete")

        if self._state == AssistantState.ASR_RUNNING and event.kind == SessionEventType.TIMEOUT:
            return self._transition(AssistantState.IDLE, None, "asr_timeout")

        if self._state == AssistantState.THINKING and event.kind == SessionEventType.DIALOG_READY:
            dialog = event.payload
            if not isinstance(dialog, DialogReply):
                raise ValueError("DIALOG_READY payload must be a DialogReply")
            return self._transition(
                AssistantState.SPEAKING,
                self._session_id,
                "dialog_ready",
                {"reply_text": dialog.reply_text, "actions": len(dialog.actions)},
            )

        if self._state == AssistantState.THINKING and event.kind == SessionEventType.TIMEOUT:
            return self._transition(
                AssistantState.SPEAKING,
                self._session_id,
                "thinking_timeout",
                {"fallback_reply": "网络暂时不可用，请稍后再试。"},
            )

        if self._state == AssistantState.SPEAKING and event.kind == SessionEventType.EXECUTION_COMPLETE:
            return self._transition(AssistantState.SPEAKING, self._session_id, "execution_complete")

        if self._state == AssistantState.SPEAKING and event.kind == SessionEventType.EXECUTION_FAILED:
            return self._transition(
                AssistantState.SPEAKING,
                self._session_id,
                "execution_failed",
                {"error_reply": "执行失败，请检查设备状态。"},
            )

        if self._state == AssistantState.SPEAKING and event.kind == SessionEventType.PLAYBACK_COMPLETE:
            return self._transition(AssistantState.IDLE, None, "playback_complete")

        if self._state == AssistantState.SPEAKING and event.kind == SessionEventType.INTERRUPT:
            new_session_id = event.session_id or uuid4().hex
            return self._transition(AssistantState.LISTENING, new_session_id, "interrupt")

        raise InvalidTransitionError(f"{self._state} cannot handle {event.kind}")

    def _ensure_session(self, event: SessionEvent) -> None:
        if not self._session_id:
            raise InvalidTransitionError("Active session is missing")
        if event.session_id and event.session_id != self._session_id:
            raise InvalidTransitionError(
                f"Event session {event.session_id} does not match active session {self._session_id}"
            )

    def _transition(
        self,
        next_state: AssistantState,
        session_id: str | None,
        reason: str,
        payload: dict[str, Any] | None = None,
    ) -> TransitionResult:
        previous = self._state
        self._state = next_state
        self._session_id = session_id
        return TransitionResult(
            state_from=previous,
            state_to=next_state,
            session_id=session_id,
            reason=reason,
            payload=payload or {},
        )
