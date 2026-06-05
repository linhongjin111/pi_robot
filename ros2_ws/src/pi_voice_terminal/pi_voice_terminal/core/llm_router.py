from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Iterable, Iterator

from ..protocols.base import ChatConnector, ConnectorErrorCode, ProtocolConnectorError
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
    provider_name: str | None = None
    fallback_reason: str | None = None
    error_code: str | None = None
    attempt_count: int = 1


@dataclass
class _ConnectorCircuitState:
    consecutive_failures: int = 0
    open_until_monotonic: float = 0.0


class _ConnectorCompatWrapper:
    def __init__(self, connector: ChatConnector, *, index: int) -> None:
        self._connector = connector
        self.connector_name = getattr(connector, "connector_name", f"connector_{index}")
        self.supports_streaming = bool(getattr(connector, "supports_streaming", True))

    def send_chat(self, **kwargs) -> OpenClawChatResult:
        return self._connector.send_chat(**kwargs)

    def stream_chat(self, **kwargs) -> Iterator[OpenClawStreamEvent]:
        yield from self._connector.stream_chat(**kwargs)


class LLMRouter:
    def __init__(
        self,
        connectors: ChatConnector | Iterable[ChatConnector],
        *,
        local_intent: LocalIntentFastPath | None = None,
        enable_fast_path: bool = False,
        retry_attempts: int = 2,
        circuit_breaker_threshold: int = 3,
        circuit_breaker_cooldown_s: float = 30.0,
        provider_order: Iterable[str] | None = None,
    ) -> None:
        if isinstance(connectors, Iterable) and not hasattr(connectors, "send_chat"):
            connector_items = tuple(connectors)
        else:
            connector_items = (connectors,)  # type: ignore[assignment]
        if not connector_items:
            raise ValueError("LLMRouter requires at least one connector")

        self._connectors = tuple(
            _ConnectorCompatWrapper(connector, index=index)
            for index, connector in enumerate(connector_items, start=1)
        )
        self._local_intent = local_intent
        self._enable_fast_path = enable_fast_path
        self._retry_attempts = max(1, retry_attempts)
        self._circuit_breaker_threshold = max(1, circuit_breaker_threshold)
        self._circuit_breaker_cooldown_s = max(1.0, circuit_breaker_cooldown_s)
        self._provider_order = tuple(
            connector_name.strip()
            for connector_name in (provider_order or ())
            if connector_name.strip()
        )
        self._circuit_state = {
            connector.connector_name: _ConnectorCircuitState() for connector in self._connectors
        }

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
            return LlmDialogResult(
                route_type=selection.route_type,
                reply=selection.local_reply,
                provider_name="local_fast_path",
            )

        if selection.gateway_request is None:
            raise ValueError("Structured dialog requires a gateway request")

        last_error: ProtocolConnectorError | None = None
        for connector in self._available_connectors(require_streaming=False):
            try:
                result, attempts = self._complete_with_connector(
                    connector=connector,
                    session_id=session_id,
                    selection=selection,
                    timeout_ms=timeout_ms,
                )
                return self._to_dialog_result(
                    session_id=session_id,
                    route_type=selection.route_type,
                    result=result,
                    provider_name=connector.connector_name,
                    attempt_count=attempts,
                )
            except ProtocolConnectorError as exc:
                last_error = exc
                continue

        fallback = self._fallback_local_reply(selection.clean_text, session_id=session_id)
        if fallback is not None:
            return LlmDialogResult(
                route_type="local_fallback",
                reply=fallback,
                run_id="local-fallback",
                provider_name="local_fast_path",
                fallback_reason=(
                    last_error.error_code if last_error is not None else ConnectorErrorCode.UNAVAILABLE.value
                ),
                error_code=last_error.error_code if last_error is not None else None,
            )

        if last_error is not None:
            raise last_error
        raise ProtocolConnectorError(
            connector_name="router",
            error_code=ConnectorErrorCode.UNAVAILABLE.value,
            message="No available LLM providers",
            retryable=True,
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

        last_error: ProtocolConnectorError | None = None
        for connector in self._available_connectors(require_streaming=True):
            try:
                yield from self._stream_with_connector(
                    connector=connector,
                    session_id=session_id,
                    selection=selection,
                    timeout_ms=timeout_ms,
                )
                return
            except ProtocolConnectorError as exc:
                last_error = exc
                continue

        fallback = self._fallback_local_reply(selection.clean_text, session_id=session_id)
        if fallback is not None:
            fallback_result = OpenClawChatResult(
                run_id="local-fallback",
                session_key=f"assistant:{session_id}",
                reply_text=fallback.reply_text,
                actions=fallback.actions,
            )
            yield OpenClawStreamEvent(
                kind="final",
                run_id="local-fallback",
                session_key=f"assistant:{session_id}",
                text=fallback.reply_text,
                result=fallback_result,
                payload={
                    "provider": "local_fast_path",
                    "fallback_reason": (
                        last_error.error_code
                        if last_error is not None
                        else ConnectorErrorCode.UNAVAILABLE.value
                    ),
                },
            )
            return

        if last_error is not None:
            raise last_error
        raise ProtocolConnectorError(
            connector_name="router",
            error_code=ConnectorErrorCode.UNAVAILABLE.value,
            message="No available LLM providers",
            retryable=True,
        )

    def _available_connectors(self, *, require_streaming: bool) -> tuple[ChatConnector, ...]:
        now = monotonic()
        ordered = list(self._connectors)
        if self._provider_order:
            ordered.sort(
                key=lambda connector: (
                    self._provider_order.index(connector.connector_name)
                    if connector.connector_name in self._provider_order
                    else len(self._provider_order)
                )
            )

        available: list[ChatConnector] = []
        deferred: list[ChatConnector] = []
        for connector in ordered:
            if require_streaming and not connector.supports_streaming:
                continue
            state = self._circuit_state[connector.connector_name]
            if state.open_until_monotonic > now:
                deferred.append(connector)
                continue
            available.append(connector)
        return tuple(available or deferred)

    def _complete_with_connector(
        self,
        *,
        connector: ChatConnector,
        session_id: str,
        selection: DialogRouteSelection,
        timeout_ms: int,
    ) -> tuple[OpenClawChatResult, int]:
        state = self._circuit_state[connector.connector_name]
        if state.open_until_monotonic > monotonic():
            raise ProtocolConnectorError(
                connector_name=connector.connector_name,
                error_code=ConnectorErrorCode.CIRCUIT_OPEN.value,
                message=f"{connector.connector_name} circuit is open",
                retryable=True,
            )
        last_error: ProtocolConnectorError | None = None
        for attempt in range(1, self._retry_attempts + 1):
            try:
                result = connector.send_chat(
                    session_key=f"assistant:{session_id}",
                    message=selection.gateway_request.message or selection.clean_text,
                    timeout_ms=timeout_ms,
                    idle_after_content_ms=selection.gateway_request.idle_after_content_ms,
                    context_messages=selection.gateway_request.context_messages,
                    allow_tools=selection.gateway_request.allow_tools,
                )
                self._record_success(connector.connector_name)
                return result, attempt
            except Exception as exc:
                normalized_error = self._normalize_connector_error(connector, exc)
                last_error = normalized_error
                circuit_opened = self._record_failure(connector.connector_name)
                if normalized_error.error_code == ConnectorErrorCode.CIRCUIT_OPEN.value:
                    break
                if circuit_opened:
                    break
                if not normalized_error.retryable or attempt >= self._retry_attempts:
                    break

        if last_error is None:
            raise ProtocolConnectorError(
                connector_name=connector.connector_name,
                error_code=ConnectorErrorCode.UNAVAILABLE.value,
                message=f"{connector.connector_name} failed without details",
                retryable=True,
            )
        raise last_error

    def _stream_with_connector(
        self,
        *,
        connector: ChatConnector,
        session_id: str,
        selection: DialogRouteSelection,
        timeout_ms: int,
    ) -> Iterator[OpenClawStreamEvent]:
        state = self._circuit_state[connector.connector_name]
        if state.open_until_monotonic > monotonic():
            raise ProtocolConnectorError(
                connector_name=connector.connector_name,
                error_code=ConnectorErrorCode.CIRCUIT_OPEN.value,
                message=f"{connector.connector_name} circuit is open",
                retryable=True,
            )
        last_error: ProtocolConnectorError | None = None
        for attempt in range(1, self._retry_attempts + 1):
            stream_started = False
            try:
                for event in connector.stream_chat(
                    session_key=f"assistant:{session_id}",
                    message=selection.gateway_request.message or selection.clean_text,
                    timeout_ms=timeout_ms,
                    idle_after_content_ms=selection.gateway_request.idle_after_content_ms,
                    context_messages=selection.gateway_request.context_messages,
                    allow_tools=selection.gateway_request.allow_tools,
                ):
                    stream_started = True
                    if event.kind == "final":
                        yield OpenClawStreamEvent(
                            kind=event.kind,
                            run_id=event.run_id,
                            session_key=event.session_key,
                            text=event.text,
                            delta=event.delta,
                            action=event.action,
                            result=event.result,
                            payload={
                                **event.payload,
                                "provider": connector.connector_name,
                            },
                        )
                        continue
                    yield event
                self._record_success(connector.connector_name)
                return
            except Exception as exc:
                normalized_error = self._normalize_connector_error(connector, exc)
                last_error = normalized_error
                circuit_opened = self._record_failure(connector.connector_name)
                if stream_started or normalized_error.error_code == ConnectorErrorCode.CIRCUIT_OPEN.value:
                    break
                if circuit_opened:
                    break
                if not normalized_error.retryable or attempt >= self._retry_attempts:
                    break

        if last_error is None:
            raise ProtocolConnectorError(
                connector_name=connector.connector_name,
                error_code=ConnectorErrorCode.UNAVAILABLE.value,
                message=f"{connector.connector_name} failed without details",
                retryable=True,
            )
        raise last_error

    def _normalize_connector_error(
        self,
        connector: ChatConnector,
        exc: Exception,
    ) -> ProtocolConnectorError:
        if isinstance(exc, ProtocolConnectorError):
            return exc
        return ProtocolConnectorError(
            connector_name=connector.connector_name,
            error_code=ConnectorErrorCode.UNAVAILABLE.value,
            message=str(exc) or f"{connector.connector_name} unavailable",
            retryable=True,
        )

    def _record_success(self, connector_name: str) -> None:
        state = self._circuit_state[connector_name]
        state.consecutive_failures = 0
        state.open_until_monotonic = 0.0

    def _record_failure(self, connector_name: str) -> bool:
        state = self._circuit_state[connector_name]
        state.consecutive_failures += 1
        if state.consecutive_failures >= self._circuit_breaker_threshold:
            state.open_until_monotonic = monotonic() + self._circuit_breaker_cooldown_s
            return True
        return False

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
        provider_name: str,
        attempt_count: int,
    ) -> LlmDialogResult:
        spoken_reply = sanitize_spoken_reply_text(result.reply_text)
        return LlmDialogResult(
            route_type=route_type,
            reply=DialogReply(
                reply_text=spoken_reply,
                actions=result.actions,
                session_id=session_id,
            ),
            run_id=result.run_id,
            provider_name=provider_name,
            attempt_count=attempt_count,
        )
