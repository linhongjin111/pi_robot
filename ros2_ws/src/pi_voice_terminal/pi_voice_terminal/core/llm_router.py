from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from ..protocols.openclaw_ws import OpenClawWsConnector
from .clients import (
    OpenClawChatRequest,
    OpenClawChatResult,
    OpenClawStreamEvent,
    build_openclaw_chat_request,
    sanitize_spoken_reply_text,
)
from .contracts import DialogReply
from .local_intent import LocalIntentFastPath


@dataclass(frozen=True)
class DialogRouteSelection:
    route_type: str
    clean_text: str
    gateway_request: OpenClawChatRequest | None = None
    local_reply: DialogReply | None = None


@dataclass(frozen=True)
class LlmDialogResult:
    route_type: str
    reply: DialogReply
    run_id: str | None = None


class LLMRouter:
    def __init__(
        self,
        connector: OpenClawWsConnector,
        *,
        local_intent: LocalIntentFastPath | None = None,
        enable_fast_path: bool = False,
    ) -> None:
        self._connector = connector
        self._local_intent = local_intent
        self._enable_fast_path = enable_fast_path

    def select_route(self, text: str, *, session_id: str) -> DialogRouteSelection:
        clean_text = (text or "").strip()
        if not clean_text:
            return DialogRouteSelection(route_type="empty", clean_text="")

        if self._enable_fast_path and self._local_intent is not None:
            local_match = self._local_intent.match(clean_text, session_id=session_id)
            if local_match is not None:
                return DialogRouteSelection(
                    route_type=local_match.route_type,
                    clean_text=clean_text,
                    local_reply=local_match.dialog,
                )

        gateway_request = build_openclaw_chat_request(clean_text)
        route_type = "llm_stream" if gateway_request.message == clean_text else "llm_structured"
        return DialogRouteSelection(
            route_type=route_type,
            clean_text=clean_text,
            gateway_request=gateway_request,
        )

    def complete_dialog(
        self,
        *,
        session_id: str,
        selection: DialogRouteSelection,
        timeout_ms: int,
    ) -> LlmDialogResult:
        if selection.local_reply is not None:
            return LlmDialogResult(route_type=selection.route_type, reply=selection.local_reply)

        if selection.gateway_request is None:
            raise ValueError("Structured dialog requires a gateway request")

        try:
            result = self._connector.send_chat(
                session_key=f"assistant:{session_id}",
                message=selection.gateway_request.message or selection.clean_text,
                timeout_ms=timeout_ms,
                idle_after_content_ms=selection.gateway_request.idle_after_content_ms,
            )
        except Exception:
            fallback = self._fallback_local_reply(selection.clean_text, session_id=session_id)
            if fallback is not None:
                return LlmDialogResult(route_type="local_fallback", reply=fallback, run_id="local-fallback")
            raise

        return self._to_dialog_result(
            session_id=session_id,
            route_type=selection.route_type,
            result=result,
        )

    def stream_dialog(
        self,
        *,
        session_id: str,
        selection: DialogRouteSelection,
        timeout_ms: int,
    ) -> Iterator[OpenClawStreamEvent]:
        if selection.gateway_request is None:
            raise ValueError("Streaming dialog requires a gateway request")
        yield from self._connector.stream_chat(
            session_key=f"assistant:{session_id}",
            message=selection.gateway_request.message or selection.clean_text,
            timeout_ms=timeout_ms,
            idle_after_content_ms=selection.gateway_request.idle_after_content_ms,
        )

    def _fallback_local_reply(self, text: str, *, session_id: str) -> DialogReply | None:
        if self._local_intent is None:
            return None
        matched = self._local_intent.match(text, session_id=session_id)
        return None if matched is None else matched.dialog

    def _to_dialog_result(
        self,
        *,
        session_id: str,
        route_type: str,
        result: OpenClawChatResult,
    ) -> LlmDialogResult:
        spoken_reply = sanitize_spoken_reply_text(result.reply_text) or "好的。"
        return LlmDialogResult(
            route_type=route_type,
            reply=DialogReply(
                reply_text=spoken_reply,
                actions=result.actions,
                session_id=session_id,
            ),
            run_id=result.run_id,
        )

