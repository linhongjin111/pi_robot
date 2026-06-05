from __future__ import annotations

from threading import Lock
from typing import Any, Iterator, Protocol
from uuid import uuid4

from ..core.clients import OpenClawChatResult, OpenClawStreamEvent
from ..core.mcp import JSON_RPC_VERSION, MCP_PROTOCOL_VERSION, DeviceMcpServer
from .base import (
    ChatConnector,
    ConnectorErrorCode,
    ProtocolConnectorError,
    build_final_stream_event,
    extract_text_content,
    normalize_transport_error,
    result_from_payload,
)


class McpTransport(Protocol):
    def request(self, *, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...


class InProcessMcpTransport:
    def __init__(self, server: DeviceMcpServer) -> None:
        self._server = server

    def request(self, *, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        del timeout_ms
        return self._server.handle_jsonrpc_payload(payload)


class McpConnector(ChatConnector):
    def __init__(
        self,
        transport: McpTransport,
        *,
        connector_name: str = "mcp",
        chat_tool_name: str = "assistant.chat",
        verify_tool_listing: bool = True,
    ) -> None:
        self._transport = transport
        self.connector_name = connector_name
        self.supports_streaming = False
        self._chat_tool_name = chat_tool_name
        self._verify_tool_listing = verify_tool_listing
        self._initialized = False
        self._initialize_lock = Lock()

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
        del context_messages, allow_tools
        try:
            self._ensure_initialized(timeout_ms=timeout_ms)
            request_id = uuid4().hex
            response = self._transport.request(
                payload={
                    "jsonrpc": JSON_RPC_VERSION,
                    "id": request_id,
                    "method": "tools/call",
                    "params": {
                        "name": self._chat_tool_name,
                        "arguments": {
                            "session_key": session_key,
                            "message": message,
                            "timeout_ms": timeout_ms,
                            "idle_after_content_ms": idle_after_content_ms,
                        },
                    },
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
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> Iterator[OpenClawStreamEvent]:
        result = self.send_chat(
            session_key=session_key,
            message=message,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
            context_messages=context_messages,
            allow_tools=allow_tools,
        )
        yield build_final_stream_event(result)

    def _ensure_initialized(self, *, timeout_ms: int) -> None:
        if self._initialized:
            return
        with self._initialize_lock:
            if self._initialized:
                return
            initialize_response = self._transport.request(
                payload={
                    "jsonrpc": JSON_RPC_VERSION,
                    "id": "initialize",
                    "method": "initialize",
                    "params": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "clientInfo": {"name": "pi-voice-terminal", "version": "0.2.0"},
                    },
                },
                timeout_ms=min(timeout_ms, 3000),
            )
            self._raise_if_error(initialize_response)
            if self._verify_tool_listing:
                tools_response = self._transport.request(
                    payload={
                        "jsonrpc": JSON_RPC_VERSION,
                        "id": "tools-list",
                        "method": "tools/list",
                        "params": {},
                    },
                    timeout_ms=min(timeout_ms, 3000),
                )
                self._raise_if_error(tools_response)
                result = tools_response.get("result")
                if not isinstance(result, dict):
                    raise ProtocolConnectorError(
                        connector_name=self.connector_name,
                        error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                        message="MCP tools/list returned an invalid result",
                        retryable=False,
                    )
                tools = result.get("tools")
                if not isinstance(tools, list):
                    raise ProtocolConnectorError(
                        connector_name=self.connector_name,
                        error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                        message="MCP tools/list did not return a tool list",
                        retryable=False,
                    )
                tool_names = {
                    tool.get("name")
                    for tool in tools
                    if isinstance(tool, dict) and isinstance(tool.get("name"), str)
                }
                if self._chat_tool_name not in tool_names:
                    raise ProtocolConnectorError(
                        connector_name=self.connector_name,
                        error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                        message=f"MCP chat tool {self._chat_tool_name} is not available",
                        retryable=False,
                    )
            self._initialized = True

    def _result_from_response(
        self,
        *,
        session_key: str,
        request_id: str,
        response: dict[str, Any],
    ) -> OpenClawChatResult:
        self._raise_if_error(response)
        result = response.get("result")
        if not isinstance(result, dict):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                message="MCP tools/call returned an invalid result",
                retryable=False,
            )
        if bool(result.get("isError")):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.REMOTE_FAILURE.value,
                message=extract_text_content(result.get("content")) or "MCP tool call failed",
                retryable=False,
                details={"result": result},
            )

        structured = result.get("structuredContent")
        normalized_payload: dict[str, Any]
        if isinstance(structured, dict):
            normalized_payload = dict(structured)
        else:
            normalized_payload = {}
        if "reply_text" not in normalized_payload:
            normalized_payload["reply_text"] = extract_text_content(result.get("content"))
        normalized_payload.setdefault("id", request_id)
        return result_from_payload(
            session_key=session_key,
            payload=normalized_payload,
            default_run_id=request_id,
        )

    def _raise_if_error(self, response: dict[str, Any]) -> None:
        error = response.get("error")
        if not isinstance(error, dict):
            return
        code = error.get("code")
        message = str(error.get("message", "MCP request failed"))
        if code in {401, 403}:
            error_code = ConnectorErrorCode.AUTH.value
            retryable = False
        elif code == 429:
            error_code = ConnectorErrorCode.RATE_LIMIT.value
            retryable = True
        elif code == -32601:
            error_code = ConnectorErrorCode.BAD_RESPONSE.value
            retryable = False
        elif isinstance(code, int) and code <= -32000:
            error_code = ConnectorErrorCode.UNAVAILABLE.value
            retryable = True
        else:
            error_code = ConnectorErrorCode.REMOTE_FAILURE.value
            retryable = False
        raise ProtocolConnectorError(
            connector_name=self.connector_name,
            error_code=error_code,
            message=message,
            retryable=retryable,
            details={"error": error},
        )

    def _translate_error(self, exc: Exception) -> ProtocolConnectorError:
        return normalize_transport_error(self.connector_name, exc)
