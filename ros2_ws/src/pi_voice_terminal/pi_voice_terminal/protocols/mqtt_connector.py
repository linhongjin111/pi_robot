from __future__ import annotations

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


class MqttRpcTransport(Protocol):
    def request(self, *, topic: str, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...


class CallbackMqttTransport:
    def __init__(self, handler: Callable[[str, dict[str, Any], int], dict[str, Any]]) -> None:
        self._handler = handler

    def request(self, *, topic: str, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        return self._handler(topic, payload, timeout_ms)


class MqttConnector(ChatConnector):
    def __init__(
        self,
        transport: MqttRpcTransport,
        *,
        request_topic: str,
        connector_name: str = "mqtt",
    ) -> None:
        self._transport = transport
        self._request_topic = request_topic
        self.connector_name = connector_name
        self.supports_streaming = False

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
            response = self._transport.request(
                topic=self._request_topic,
                payload={
                    "type": "assistant.chat",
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
                message="MQTT connector returned an invalid response",
                retryable=False,
            )

        error = response.get("error")
        if isinstance(error, dict):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(error.get("code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(error.get("message", "MQTT RPC failed")),
                retryable=bool(error.get("retryable", False)),
                details={"error": error, "topic": self._request_topic},
            )

        if response.get("ok") is False:
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(response.get("error_code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(response.get("message", "MQTT RPC failed")),
                retryable=bool(response.get("retryable", False)),
                details={"topic": self._request_topic},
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
