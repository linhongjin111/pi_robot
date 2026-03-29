from __future__ import annotations

from dataclasses import dataclass

from .envelopes import DialogReplyEnvelope, now_ms
from .llm_router import DialogRouteSelection, LLMRouter
from .state_machine import (
    AssistantState,
    InvalidTransitionError,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
    TransitionResult,
)


@dataclass(frozen=True)
class DialogTurnPlan:
    route_type: str
    envelope: DialogReplyEnvelope | None = None
    route_selection: DialogRouteSelection | None = None


class SessionOrchestrator:
    def __init__(
        self,
        *,
        llm_router: LLMRouter,
        state_machine: SessionStateMachine | None = None,
    ) -> None:
        self._llm_router = llm_router
        self._state_machine = state_machine or SessionStateMachine()

    @property
    def state_machine(self) -> SessionStateMachine:
        return self._state_machine

    @property
    def state(self) -> AssistantState:
        return self._state_machine.state

    @property
    def session_id(self) -> str | None:
        return self._state_machine.session_id

    def dispatch(
        self,
        event_type: SessionEventType,
        *,
        session_id: str | None = None,
        payload: object | None = None,
    ) -> TransitionResult | None:
        try:
            return self._state_machine.handle(
                SessionEvent(kind=event_type, session_id=session_id, payload=payload)
            )
        except InvalidTransitionError:
            return None

    def plan_dialog(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        input_text: str,
        asr_error: str | None,
    ) -> DialogTurnPlan:
        clean_text = input_text.strip()
        if not clean_text:
            return DialogTurnPlan(
                route_type="empty",
                envelope=DialogReplyEnvelope(
                    session_id=session_id,
                    reply_text="没听清，请再说一遍。",
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    latency_ms=0,
                    error=asr_error or "empty transcription",
                ),
            )

        route_selection = self._llm_router.select_route(clean_text, session_id=session_id)
        if route_selection.local_reply is None:
            return DialogTurnPlan(
                route_type=route_selection.route_type,
                route_selection=route_selection,
            )

        return DialogTurnPlan(
            route_type=route_selection.route_type,
            envelope=DialogReplyEnvelope(
                session_id=session_id,
                reply_text=route_selection.local_reply.reply_text,
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                latency_ms=0,
                actions=[
                    {"name": action.name, "arguments": action.arguments}
                    for action in route_selection.local_reply.actions
                ],
            ),
            route_selection=route_selection,
        )

