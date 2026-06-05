from __future__ import annotations

import json
from collections.abc import Mapping
from enum import Enum
from typing import Any, Iterator, Protocol
from uuid import uuid4

from ..core.clients import OpenClawChatResult, OpenClawGatewayError, OpenClawStreamEvent
from ..core.contracts import SkillAction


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
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> OpenClawChatResult: ...

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> Iterator[OpenClawStreamEvent]: ...


def extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""

    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "text":
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n\n".join(parts)


def normalize_action_payloads(items: Any) -> list[SkillAction]:
    if not isinstance(items, list):
        return []

    actions: list[SkillAction] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        arguments = item.get("arguments")
        if not isinstance(name, str):
            continue
        normalized_arguments = arguments if isinstance(arguments, dict) else {}
        try:
            action = SkillAction(name=name.strip(), arguments=normalized_arguments).normalized()
        except ValueError:
            continue
        key = f"{action.name}:{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
        if key in seen:
            continue
        seen.add(key)
        actions.append(action)
    return actions


def build_final_stream_event(result: OpenClawChatResult) -> OpenClawStreamEvent:
    return OpenClawStreamEvent(
        kind="final",
        run_id=result.run_id,
        session_key=result.session_key,
        text=result.reply_text,
        result=result,
        payload=result.final_chat_event,
    )


def result_from_payload(
    *,
    session_key: str,
    payload: Mapping[str, Any],
    default_run_id: str | None = None,
) -> OpenClawChatResult:
    structured = payload.get("structuredContent")
    if not isinstance(structured, Mapping):
        structured = {}
    nested_result = payload.get("result")
    if not isinstance(nested_result, Mapping):
        nested_result = {}
    nested_data = payload.get("data")
    if not isinstance(nested_data, Mapping):
        nested_data = {}

    reply_text_candidates = (
        structured.get("reply_text"),
        structured.get("text"),
        payload.get("reply_text"),
        payload.get("text"),
        nested_result.get("reply_text"),
        nested_result.get("text"),
        nested_data.get("reply_text"),
        nested_data.get("text"),
    )
    reply_text = next(
        (
            candidate.strip()
            for candidate in reply_text_candidates
            if isinstance(candidate, str) and candidate.strip()
        ),
        "",
    )
    if not reply_text:
        reply_text = extract_text_content(payload.get("content"))

    actions = normalize_action_payloads(
        structured.get("actions")
        or payload.get("actions")
        or nested_result.get("actions")
        or nested_data.get("actions")
    )

    run_id_candidates = (
        payload.get("run_id"),
        payload.get("runId"),
        payload.get("id"),
        nested_result.get("run_id"),
        nested_result.get("runId"),
        nested_result.get("id"),
        nested_data.get("run_id"),
        nested_data.get("runId"),
        nested_data.get("id"),
        default_run_id,
        uuid4().hex,
    )
    run_id = next(
        (
            candidate.strip()
            for candidate in run_id_candidates
            if isinstance(candidate, str) and candidate.strip()
        ),
        uuid4().hex,
    )

    materialized_payload = dict(payload)
    return OpenClawChatResult(
        run_id=run_id,
        session_key=session_key,
        reply_text=reply_text,
        actions=actions,
        final_response=materialized_payload,
        final_chat_event=materialized_payload,
        tool_events=(
            [
                {
                    "actions": [
                        {"name": action.name, "arguments": action.arguments} for action in actions
                    ]
                }
            ]
            if actions
            else []
        ),
    )


def normalize_transport_error(connector_name: str, exc: Exception) -> ProtocolConnectorError:
    if isinstance(exc, ProtocolConnectorError):
        return exc
    if isinstance(exc, TimeoutError):
        return ProtocolConnectorError(
            connector_name=connector_name,
            error_code=ConnectorErrorCode.TIMEOUT.value,
            message=str(exc) or "connector timed out",
            retryable=True,
        )
    if isinstance(exc, PermissionError):
        return ProtocolConnectorError(
            connector_name=connector_name,
            error_code=ConnectorErrorCode.AUTH.value,
            message=str(exc) or "connector permission denied",
            retryable=False,
        )
    if isinstance(exc, (ValueError, TypeError, json.JSONDecodeError)):
        return ProtocolConnectorError(
            connector_name=connector_name,
            error_code=ConnectorErrorCode.BAD_RESPONSE.value,
            message=str(exc) or "connector returned an invalid response",
            retryable=False,
        )
    if isinstance(exc, (ConnectionError, OSError)):
        return ProtocolConnectorError(
            connector_name=connector_name,
            error_code=ConnectorErrorCode.UNAVAILABLE.value,
            message=str(exc) or "connector unavailable",
            retryable=True,
        )
    return ProtocolConnectorError(
        connector_name=connector_name,
        error_code=ConnectorErrorCode.REMOTE_FAILURE.value,
        message=str(exc) or "connector request failed",
        retryable=False,
    )


def normalize_openclaw_error(connector_name: str, exc: Exception) -> ProtocolConnectorError:
    if isinstance(exc, OpenClawGatewayError):
        details = exc.details
        status_code = details.get("status_code")
        lowered_message = str(exc).lower()
        if status_code in {401, 403} or "api key" in lowered_message or "auth" in lowered_message:
            return ProtocolConnectorError(
                connector_name=connector_name,
                error_code=ConnectorErrorCode.AUTH.value,
                message=str(exc),
                retryable=False,
                details=details,
            )
        if status_code == 429:
            return ProtocolConnectorError(
                connector_name=connector_name,
                error_code=ConnectorErrorCode.RATE_LIMIT.value,
                message=str(exc),
                retryable=True,
                details=details,
            )
        if isinstance(status_code, int) and status_code >= 500:
            return ProtocolConnectorError(
                connector_name=connector_name,
                error_code=ConnectorErrorCode.UNAVAILABLE.value,
                message=str(exc),
                retryable=True,
                details=details,
            )
        return ProtocolConnectorError(
            connector_name=connector_name,
            error_code=ConnectorErrorCode.REMOTE_FAILURE.value,
            message=str(exc),
            retryable=False,
            details=details,
        )
    return normalize_transport_error(connector_name, exc)
