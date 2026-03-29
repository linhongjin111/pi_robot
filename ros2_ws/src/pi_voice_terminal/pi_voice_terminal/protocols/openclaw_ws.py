from __future__ import annotations

from typing import Iterator

from ..core.clients import (
    OpenClawChatResult,
    OpenClawGatewayClient,
    OpenClawGatewayError,
    OpenClawStreamEvent,
)
from .base import ChatConnector, ConnectorErrorCode, ProtocolConnectorError


class OpenClawWsConnector(ChatConnector):
    def __init__(self, client: OpenClawGatewayClient, *, connector_name: str = "openclaw_ws") -> None:
        self._client = client
        self.connector_name = connector_name
        self.supports_streaming = True

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> OpenClawChatResult:
        try:
            return self._client.send_chat(
                session_key=session_key,
                message=message,
                timeout_ms=timeout_ms,
                idle_after_content_ms=idle_after_content_ms,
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
        try:
            yield from self._client.stream_chat(
                session_key=session_key,
                message=message,
                timeout_ms=timeout_ms,
                idle_after_content_ms=idle_after_content_ms,
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

    def _translate_error(self, exc: Exception) -> ProtocolConnectorError:
        if isinstance(exc, ProtocolConnectorError):
            return exc
        if isinstance(exc, TimeoutError):
            return ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.TIMEOUT.value,
                message=str(exc) or "connector timed out",
                retryable=True,
            )
        if isinstance(exc, OpenClawGatewayError):
            details = exc.details
            status_code = details.get("status_code")
            if status_code in {401, 403} or "api key" in str(exc).lower():
                return ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.AUTH.value,
                    message=str(exc),
                    retryable=False,
                    details=details,
                )
            if status_code == 429:
                return ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.RATE_LIMIT.value,
                    message=str(exc),
                    retryable=True,
                    details=details,
                )
            if isinstance(status_code, int) and status_code >= 500:
                return ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.UNAVAILABLE.value,
                    message=str(exc),
                    retryable=True,
                    details=details,
                )
            return ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.REMOTE_FAILURE.value,
                message=str(exc),
                retryable=False,
                details=details,
            )
        return ProtocolConnectorError(
            connector_name=self.connector_name,
            error_code=ConnectorErrorCode.UNAVAILABLE.value,
            message=str(exc) or "connector unavailable",
            retryable=True,
        )
