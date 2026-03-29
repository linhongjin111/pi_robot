from __future__ import annotations

from enum import Enum
from typing import Iterator, Protocol

from ..core.clients import OpenClawChatResult, OpenClawStreamEvent


class ConnectorErrorCode(str, Enum):
    TIMEOUT = "timeout"
    AUTH = "auth_error"
    RATE_LIMIT = "rate_limited"
    UNAVAILABLE = "unavailable"
    BAD_RESPONSE = "bad_response"
    REMOTE_FAILURE = "remote_failure"
    CIRCUIT_OPEN = "circuit_open"


class ProtocolConnectorError(RuntimeError):
    def __init__(
        self,
        *,
        connector_name: str,
        error_code: str,
        message: str,
        retryable: bool,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.connector_name = connector_name
        self.error_code = error_code
        self.retryable = retryable
        self.details = details or {}


class ChatConnector(Protocol):
    connector_name: str
    supports_streaming: bool

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> OpenClawChatResult: ...

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> Iterator[OpenClawStreamEvent]: ...
