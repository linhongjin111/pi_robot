from __future__ import annotations

from typing import Iterator

from ..core.clients import OpenClawChatResult, OpenClawGatewayClient, OpenClawStreamEvent


class OpenClawWsConnector:
    def __init__(self, client: OpenClawGatewayClient) -> None:
        self._client = client

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> OpenClawChatResult:
        return self._client.send_chat(
            session_key=session_key,
            message=message,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
        )

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> Iterator[OpenClawStreamEvent]:
        yield from self._client.stream_chat(
            session_key=session_key,
            message=message,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
        )

