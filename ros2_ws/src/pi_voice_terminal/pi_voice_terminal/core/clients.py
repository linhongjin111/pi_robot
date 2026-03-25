from __future__ import annotations

import json
import platform
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx
from websockets.sync.client import connect as ws_connect

from .contracts import SkillAction


class OpenClawGatewayError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


@dataclass(frozen=True)
class WhisperTranscription:
    text: str
    language: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PiperSynthesis:
    audio: bytes
    content_type: str


@dataclass(frozen=True)
class OpenClawChatResult:
    run_id: str
    session_key: str
    reply_text: str
    actions: list[SkillAction]
    final_response: dict[str, Any] = field(default_factory=dict)
    final_chat_event: dict[str, Any] = field(default_factory=dict)
    tool_events: list[dict[str, Any]] = field(default_factory=list)


def _extract_text_parts(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content.strip()] if content.strip() else []
    if not isinstance(content, list):
        return []
    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") in {"text", "input_text", "output_text"} and isinstance(item.get("text"), str):
            text = item["text"].strip()
            if text:
                parts.append(text)
    return parts


def extract_text_from_openclaw_message(message: dict[str, Any] | None) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    parts = _extract_text_parts(content)
    return "\n\n".join(parts).strip()


def extract_actions_from_tool_events(events: list[dict[str, Any]]) -> list[SkillAction]:
    actions: list[SkillAction] = []
    seen_tool_call_ids: set[str] = set()
    for event in events:
        if not isinstance(event, dict):
            continue
        data = event.get("data")
        if not isinstance(data, dict) or data.get("phase") != "start":
            continue
        tool_call_id = str(data.get("toolCallId", "")).strip()
        if tool_call_id and tool_call_id in seen_tool_call_ids:
            continue
        name = str(data.get("name", "")).strip()
        args = data.get("args")
        if not isinstance(args, dict):
            args = {}
        action = SkillAction(name=name, arguments=args)
        try:
            action.validate()
        except ValueError:
            continue
        actions.append(action)
        if tool_call_id:
            seen_tool_call_ids.add(tool_call_id)
    return actions


def extract_text_from_response_payload(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return ""

    message = payload.get("message")
    if isinstance(message, dict):
        text = extract_text_from_openclaw_message(message)
        if text:
            return text

    payloads = payload.get("payloads")
    if isinstance(payloads, list):
        texts = [
            part.get("text", "").strip()
            for part in payloads
            if isinstance(part, dict) and isinstance(part.get("text"), str) and part.get("text", "").strip()
        ]
        if texts:
            return "\n\n".join(texts)

    output = payload.get("output")
    if isinstance(output, list):
        collected: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "message":
                collected.extend(_extract_text_parts(item.get("content")))
        if collected:
            return "\n\n".join(collected)

    return ""


class WhisperHttpClient:
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s)

    def transcribe_file(self, file_path: str, *, language: str | None = None) -> WhisperTranscription:
        path = Path(file_path)
        with path.open("rb") as audio_file:
            response = self._client.post(
                "/inference",
                data={
                    "response_format": "json",
                    **({"language": language} if language and language != "auto" else {}),
                },
                files={"file": (path.name, audio_file, "audio/wav")},
            )
        response.raise_for_status()

        if "application/json" not in response.headers.get("content-type", ""):
            text = response.text.strip()
            return WhisperTranscription(text=text, raw={"text": text})

        payload = response.json()
        text = ""
        if isinstance(payload, dict):
            if isinstance(payload.get("text"), str):
                text = payload["text"].strip()
            elif isinstance(payload.get("result"), str):
                text = payload["result"].strip()
            elif isinstance(payload.get("segments"), list):
                text = " ".join(
                    str(segment.get("text", "")).strip()
                    for segment in payload["segments"]
                    if isinstance(segment, dict)
                ).strip()
            language = payload.get("language") if isinstance(payload.get("language"), str) else language
        else:
            text = str(payload).strip()
            payload = {"text": text}

        return WhisperTranscription(text=text, language=language, raw=payload)


class PiperHttpClient:
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s)

    def synthesize(self, text: str, *, voice: str | None = None) -> PiperSynthesis:
        payload: dict[str, Any] = {"text": text}
        if voice:
            payload["voice"] = voice

        response = self._client.post("/", json=payload)
        response.raise_for_status()
        return PiperSynthesis(
            audio=response.content,
            content_type=response.headers.get("content-type", "audio/wav"),
        )


class OpenClawGatewayClient:
    def __init__(
        self,
        url: str,
        *,
        token: str | None = None,
        timeout_s: float = 45.0,
        client_version: str = "0.1.0",
    ) -> None:
        self._url = url
        self._token = token
        self._timeout_s = timeout_s
        self._client_version = client_version

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None = None,
        timeout_ms: int = 30000,
    ) -> OpenClawChatResult:
        chat_request_id = uuid4().hex
        connect_request_id: str | None = None
        run_id = idempotency_key or uuid4().hex
        final_response: dict[str, Any] | None = None
        final_chat_event: dict[str, Any] | None = None
        tool_events: list[dict[str, Any]] = []

        with ws_connect(self._url, open_timeout=self._timeout_s, close_timeout=1.0, max_size=10 * 1024 * 1024) as ws:
            deadline = monotonic() + (timeout_ms / 1000)
            connect_sent = False

            while monotonic() < deadline:
                remaining = max(0.1, deadline - monotonic())
                raw_frame = ws.recv(timeout=remaining)
                frame = json.loads(raw_frame if isinstance(raw_frame, str) else raw_frame.decode("utf-8"))

                frame_type = frame.get("type")
                if frame_type == "event":
                    event_name = frame.get("event")
                    payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}

                    if event_name == "connect.challenge" and not connect_sent:
                        connect_request_id = uuid4().hex
                        ws.send(
                            json.dumps(
                                {
                                    "type": "req",
                                    "id": connect_request_id,
                                    "method": "connect",
                                    "params": self._build_connect_params(),
                                }
                            )
                        )
                        connect_sent = True
                        continue

                    if payload.get("runId") != run_id:
                        continue

                    if event_name == "chat":
                        state = payload.get("state")
                        if state == "error":
                            raise OpenClawGatewayError(
                                str(payload.get("errorMessage", "OpenClaw chat failed"))
                            )
                        if state == "final":
                            final_chat_event = payload
                    elif event_name == "agent" and payload.get("stream") == "tool":
                        tool_events.append(payload)

                elif frame_type == "res":
                    response_id = frame.get("id")
                    if not bool(frame.get("ok")):
                        error = frame.get("error") if isinstance(frame.get("error"), dict) else {}
                        raise OpenClawGatewayError(
                            str(error.get("message", "Gateway request failed")),
                            details=error,
                        )

                    payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}

                    if response_id == connect_request_id:
                        ws.send(
                            json.dumps(
                                {
                                    "type": "req",
                                    "id": chat_request_id,
                                    "method": "chat.send",
                                    "params": {
                                        "sessionKey": session_key,
                                        "message": message,
                                        "idempotencyKey": run_id,
                                        "timeoutMs": timeout_ms,
                                    },
                                }
                            )
                        )
                        continue

                    if response_id == chat_request_id:
                        status = str(payload.get("status", "")).lower()
                        if status in {"accepted", "started", "queued", "in_flight"}:
                            continue
                        if status in {"error", "failed"}:
                            raise OpenClawGatewayError(str(payload.get("summary", "OpenClaw chat failed")))
                        final_response = payload

                if final_response is not None and final_chat_event is not None:
                    break

        if final_response is None and final_chat_event is None:
            raise TimeoutError(f"Timed out waiting for OpenClaw response for session {session_key}")

        reply_text = extract_text_from_openclaw_message(
            final_chat_event.get("message") if final_chat_event else None
        )
        if not reply_text:
            reply_text = extract_text_from_response_payload(final_response)

        actions = extract_actions_from_tool_events(tool_events)
        return OpenClawChatResult(
            run_id=run_id,
            session_key=session_key,
            reply_text=reply_text,
            actions=actions,
            final_response=final_response or {},
            final_chat_event=final_chat_event or {},
            tool_events=tool_events,
        )

    def _build_connect_params(self) -> dict[str, Any]:
        auth: dict[str, str] | None = {"token": self._token} if self._token else None
        return {
            "minProtocol": 3,
            "maxProtocol": 3,
            "client": {
                "id": "gateway-client",
                "displayName": "pi-voice-terminal",
                "version": self._client_version,
                "platform": platform.system().lower(),
                "mode": "backend",
            },
            "caps": ["tool-events"],
            "role": "operator",
            "scopes": ["operator.admin"],
            **({"auth": auth} if auth else {}),
        }
