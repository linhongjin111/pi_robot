from __future__ import annotations

from threading import Lock
from typing import Any, Callable, Iterator, Protocol
from uuid import uuid4

from ..core.clients import OpenClawChatResult, OpenClawStreamEvent
from .base import (
    ChatConnector,
    ConnectorErrorCode,
    ProtocolConnectorError,
    build_final_stream_event,
    normalize_transport_error,
    result_from_payload,
)


class SerialRpcTransport(Protocol):
    def call(self, *, method: str, params: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...


class CallbackSerialRpcTransport:
    def __init__(self, handler: Callable[[str, dict[str, Any], int], dict[str, Any]]) -> None:
        self._handler = handler

    def call(self, *, method: str, params: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        return self._handler(method, params, timeout_ms)


class SerialRpcConnector(ChatConnector):
    def __init__(
        self,
        transport: SerialRpcTransport,
        *,
        connector_name: str = "serial_rpc",
        handshake_method: str = "session.hello",
        chat_method: str = "chat.send",
    ) -> None:
        self._transport = transport
        self.connector_name = connector_name
        self.supports_streaming = False
        self._handshake_method = handshake_method
        self._chat_method = chat_method
        self._handshake_complete = False
        self._handshake_lock = Lock()

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> OpenClawChatResult:
        request_id = uuid4().hex
        try:
            self._ensure_handshake(timeout_ms=timeout_ms)
            response = self._transport.call(
                method=self._chat_method,
                params={
                    "id": request_id,
                    "session_key": session_key,
                    "message": message,
                    "timeout_ms": timeout_ms,
                    "idle_after_content_ms": idle_after_content_ms,
                },
                timeout_ms=timeout_ms,
            )
            return self._result_from_response(
                session_key=session_key,
                request_id=request_id,
                response=response,
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> Iterator[OpenClawStreamEvent]:
        result = self.send_chat(
            session_key=session_key,
            message=message,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
        )
        yield build_final_stream_event(result)

    def _ensure_handshake(self, *, timeout_ms: int) -> None:
        if self._handshake_complete:
            return
        with self._handshake_lock:
            if self._handshake_complete:
                return
            response = self._transport.call(
                method=self._handshake_method,
                params={"protocol": "assistant.serial.rpc.v1"},
                timeout_ms=min(timeout_ms, 2000),
            )
            if not isinstance(response, dict):
                raise ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                    message="Serial RPC handshake returned an invalid response",
                    retryable=False,
                )
            if response.get("ok") is False:
                raise ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=str(response.get("error_code", ConnectorErrorCode.AUTH.value)),
                    message=str(response.get("message", "Serial RPC handshake failed")),
                    retryable=bool(response.get("retryable", False)),
                    details={"response": response},
                )
            self._handshake_complete = True

    def _result_from_response(
        self,
        *,
        session_key: str,
        request_id: str,
        response: dict[str, Any],
    ) -> OpenClawChatResult:
        if not isinstance(response, dict):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                message="Serial RPC returned an invalid response",
                retryable=False,
            )
        if response.get("ok") is False:
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(response.get("error_code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(response.get("message", "Serial RPC request failed")),
                retryable=bool(response.get("retryable", False)),
                details={"response": response},
            )
        result = response.get("result")
        payload = result if isinstance(result, dict) else response
        normalized_payload = dict(payload)
        normalized_payload.setdefault("id", response.get("id") or request_id)
        return result_from_payload(
            session_key=session_key,
            payload=normalized_payload,
            default_run_id=request_id,
        )

    def _translate_error(self, exc: Exception) -> ProtocolConnectorError:
        return normalize_transport_error(self.connector_name, exc)
