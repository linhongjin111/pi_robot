from __future__ import annotations

from typing import Iterator

from ..core.clients import OpenClawChatResult, OpenClawGatewayClient, OpenClawStreamEvent
from .base import ChatConnector, ProtocolConnectorError, normalize_openclaw_error


class OpenAIHttpConnector(ChatConnector):
    def __init__(self, client: OpenClawGatewayClient, *, connector_name: str = "openai_http") -> None:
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
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> OpenClawChatResult:
        try:
            return self._client.send_chat(
                session_key=session_key,
                message=message,
                timeout_ms=timeout_ms,
                idle_after_content_ms=idle_after_content_ms,
                context_messages=context_messages,
                allow_tools=allow_tools,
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
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> Iterator[OpenClawStreamEvent]:
        try:
            yield from self._client.stream_chat(
                session_key=session_key,
                message=message,
                timeout_ms=timeout_ms,
                idle_after_content_ms=idle_after_content_ms,
                context_messages=context_messages,
                allow_tools=allow_tools,
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

    def _translate_error(self, exc: Exception) -> ProtocolConnectorError:
        return normalize_openclaw_error(self.connector_name, exc)
