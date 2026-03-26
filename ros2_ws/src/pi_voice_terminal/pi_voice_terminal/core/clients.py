from __future__ import annotations

import json
import platform
import re
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic, time
from typing import Any
from uuid import uuid4

import httpx
from websockets.sync.client import connect as ws_connect

from .contracts import SkillAction
from .device_auth import (
    build_device_auth_payload_v3,
    load_device_auth_token,
    load_or_create_device_identity,
    public_key_raw_base64url_from_pem,
    sign_device_payload,
    store_device_auth_token,
)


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


@dataclass(frozen=True)
class OpenClawChatRequest:
    message: str
    idle_after_content_ms: int


_THINK_BLOCK_PATTERN = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_FINAL_REPLY_MARKERS = (
    "最终回答：",
    "最终回答:",
    "最终答案：",
    "最终答案:",
    "Final answer:",
    "Final Answer:",
)
_REASONING_PREFIXES = (
    "思考",
    "分析",
    "推理",
    "reasoning",
    "thought",
    "让我先",
    "让我来",
    "我先",
    "先让我",
    "先确认",
    "先分析",
)
_LOCAL_ACTION_HINTS = (
    "灯",
    "led",
    "红灯",
    "绿灯",
    "蓝灯",
    "颜色",
    "音量",
    "声音",
    "扬声器",
    "喇叭",
    "servo",
    "舵机",
    "状态",
    "设备状态",
    "系统状态",
)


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


def _session_key_matches(payload_session_key: str, expected_session_key: str) -> bool:
    candidate = payload_session_key.strip()
    expected = expected_session_key.strip()
    if not candidate or not expected:
        return False
    return candidate == expected or candidate.endswith(f":{expected}")


def _merge_reply_text(current: str, incoming: str) -> str:
    next_text = incoming.strip()
    if not next_text:
        return current
    if not current:
        return next_text
    if next_text == current or next_text in current:
        return current
    if current in next_text or next_text.startswith(current):
        return next_text
    if current.endswith(next_text):
        return current
    max_overlap = min(len(current), len(next_text))
    for overlap in range(max_overlap, 0, -1):
        if current.endswith(next_text[:overlap]):
            return f"{current}{next_text[overlap:]}"
    return f"{current}{next_text}"


def extract_text_from_agent_stream_payload(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return ""

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    text = data.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()

    message = data.get("message") if isinstance(data.get("message"), dict) else None
    if message:
        extracted = extract_text_from_openclaw_message(message)
        if extracted:
            return extracted

    direct_message = payload.get("message") if isinstance(payload.get("message"), dict) else None
    if direct_message:
        extracted = extract_text_from_openclaw_message(direct_message)
        if extracted:
            return extracted

    return extract_text_from_response_payload(payload)


def _looks_like_reasoning_line(line: str) -> bool:
    normalized = line.strip()
    if not normalized:
        return False
    lowered = normalized.casefold()
    return any(lowered.startswith(prefix.casefold()) for prefix in _REASONING_PREFIXES)


def sanitize_spoken_reply_text(text: str) -> str:
    candidate = (text or "").strip()
    if not candidate:
        return ""

    structured = extract_structured_reply_from_text(candidate)
    if structured is not None:
        return structured[0].strip()

    candidate = _THINK_BLOCK_PATTERN.sub("", candidate).strip()
    if not candidate:
        return ""

    for marker in _FINAL_REPLY_MARKERS:
        if marker in candidate:
            candidate = candidate.rsplit(marker, 1)[-1].strip()

    paragraphs = [item.strip() for item in re.split(r"\n\s*\n", candidate) if item.strip()]
    if len(paragraphs) > 1:
        non_reasoning_paragraphs = [item for item in paragraphs if not _looks_like_reasoning_line(item)]
        if non_reasoning_paragraphs:
            candidate = non_reasoning_paragraphs[-1]
        else:
            candidate = paragraphs[-1]

    lines = [item.strip() for item in candidate.splitlines() if item.strip()]
    if len(lines) > 1:
        non_reasoning_lines = [item for item in lines if not _looks_like_reasoning_line(item)]
        if non_reasoning_lines:
            candidate = non_reasoning_lines[-1]
        else:
            candidate = lines[-1]

    return candidate.strip()


def _looks_like_local_action_request(text: str) -> bool:
    request = (text or "").strip().casefold()
    if not request:
        return False
    return any(hint.casefold() in request for hint in _LOCAL_ACTION_HINTS)


def build_openclaw_chat_request(user_text: str) -> OpenClawChatRequest:
    request = (user_text or "").strip()
    if not request:
        return OpenClawChatRequest(message="", idle_after_content_ms=1800)

    if not _looks_like_local_action_request(request):
        return OpenClawChatRequest(message=request, idle_after_content_ms=1800)

    return OpenClawChatRequest(
        message=(
            "你是树莓派语音终端的本地动作规划器。"
            "请优先给出紧凑结果，不要输出思考过程、不要输出 Markdown。"
            "如果用户请求可以映射到本地技能，请只输出一个 JSON 对象，格式为 "
            '{"reply_text":"好的，已帮你打开灯。","actions":[{"name":"set_led","arguments":{"on":true,"color":"green"}}]}。'
            "可用技能只有 set_led、servo_wave、query_status、set_volume。"
            "颜色只允许 red、green、blue；音量范围 0 到 100；query_status 的 arguments 必须是空对象。"
            f"用户请求：{request}"
        ),
        idle_after_content_ms=600,
    )


def extract_structured_reply_from_text(text: str) -> tuple[str, list[SkillAction]] | None:
    candidate = text.strip()
    if not candidate:
        return None

    decoder = json.JSONDecoder()
    parsed_payload: dict[str, Any] | None = None
    for index, char in enumerate(candidate):
        if char != "{":
            continue
        try:
            decoded, _ = decoder.raw_decode(candidate[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(decoded, dict):
            parsed_payload = decoded
            break

    if parsed_payload is None:
        return None

    reply_text = parsed_payload.get("reply_text")
    actions_payload = parsed_payload.get("actions")
    if not isinstance(reply_text, str):
        reply_text = ""
    if not isinstance(actions_payload, list):
        actions_payload = []

    actions: list[SkillAction] = []
    for item in actions_payload:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        arguments = item.get("arguments")
        if not isinstance(name, str):
            continue
        if not isinstance(arguments, dict):
            arguments = {}
        action = SkillAction(name=name.strip(), arguments=arguments)
        try:
            action.validate()
        except ValueError:
            continue
        actions.append(action)

    if not reply_text.strip() and not actions:
        return None
    return reply_text.strip(), actions


def merge_actions(*action_groups: list[SkillAction]) -> list[SkillAction]:
    merged: list[SkillAction] = []
    seen: set[str] = set()
    for group in action_groups:
        for action in group:
            key = f"{action.name}:{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
            if key in seen:
                continue
            merged.append(action)
            seen.add(key)
    return merged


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
        state_dir: str | None = None,
        timeout_s: float = 45.0,
        idle_after_content_ms: int = 600,
        client_version: str = "0.1.0",
    ) -> None:
        self._url = url
        self._token = token
        self._state_dir = str(
            Path(state_dir or "~/.local/state/pi-voice-terminal/openclaw-client").expanduser()
        )
        self._timeout_s = timeout_s
        self._idle_after_content_s = max(0.1, idle_after_content_ms / 1000)
        self._client_version = client_version
        self._device_identity = load_or_create_device_identity(self._state_dir)

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None = None,
        timeout_ms: int = 30000,
        idle_after_content_ms: int | None = None,
    ) -> OpenClawChatResult:
        chat_request_id = uuid4().hex
        connect_request_id: str | None = None
        requested_run_id = idempotency_key or uuid4().hex
        observed_run_id = requested_run_id
        final_response: dict[str, Any] | None = None
        final_chat_event: dict[str, Any] | None = None
        latest_chat_event: dict[str, Any] | None = None
        tool_events: list[dict[str, Any]] = []
        latest_reply_text = ""
        last_activity_at: float | None = None

        effective_idle_after_content_s = (
            self._idle_after_content_s
            if idle_after_content_ms is None
            else max(0.1, idle_after_content_ms / 1000)
        )

        with ws_connect(
            self._url,
            open_timeout=self._timeout_s,
            close_timeout=1.0,
            max_size=10 * 1024 * 1024,
        ) as ws:
            deadline = monotonic() + (timeout_ms / 1000)
            connect_sent = False

            while monotonic() < deadline:
                has_partial_content = bool(latest_reply_text or tool_events or final_chat_event)
                if (
                    has_partial_content
                    and last_activity_at
                    and monotonic() - last_activity_at >= effective_idle_after_content_s
                ):
                    break

                remaining = max(0.1, deadline - monotonic())
                receive_timeout = (
                    min(remaining, effective_idle_after_content_s)
                    if has_partial_content and last_activity_at
                    else remaining
                )
                try:
                    raw_frame = ws.recv(timeout=receive_timeout)
                except TimeoutError:
                    if has_partial_content and last_activity_at:
                        break
                    raise
                frame = json.loads(raw_frame if isinstance(raw_frame, str) else raw_frame.decode("utf-8"))

                frame_type = frame.get("type")
                if frame_type == "event":
                    event_name = frame.get("event")
                    payload = frame.get("payload") if isinstance(frame.get("payload"), dict) else {}

                    if event_name == "connect.challenge" and not connect_sent:
                        nonce = payload.get("nonce")
                        if not isinstance(nonce, str) or not nonce.strip():
                            raise OpenClawGatewayError("gateway connect challenge missing nonce")
                        connect_request_id = uuid4().hex
                        ws.send(
                            json.dumps(
                                {
                                    "type": "req",
                                    "id": connect_request_id,
                                    "method": "connect",
                                    "params": self._build_connect_params(nonce=nonce.strip()),
                                }
                            )
                        )
                        connect_sent = True
                        continue

                    if event_name == "chat":
                        state = str(payload.get("state", "")).lower()
                        if state == "error":
                            raise OpenClawGatewayError(
                                str(payload.get("errorMessage", "OpenClaw chat failed"))
                            )
                        payload_session_key = str(payload.get("sessionKey", "")).strip()
                        if _session_key_matches(payload_session_key, session_key):
                            payload_run_id = payload.get("runId")
                            if isinstance(payload_run_id, str) and payload_run_id.strip():
                                observed_run_id = payload_run_id.strip()
                            reply_text = extract_text_from_response_payload(payload)
                            if reply_text:
                                latest_reply_text = _merge_reply_text(latest_reply_text, reply_text)
                                latest_chat_event = payload
                                last_activity_at = monotonic()
                            if state == "final":
                                final_chat_event = payload
                                if tool_events and last_activity_at is None:
                                    last_activity_at = monotonic()
                    elif event_name == "agent" and payload.get("stream") == "tool":
                        payload_session_key = str(payload.get("sessionKey", "")).strip()
                        if _session_key_matches(payload_session_key, session_key):
                            tool_events.append(payload)
                            payload_run_id = payload.get("runId")
                            if isinstance(payload_run_id, str) and payload_run_id.strip():
                                observed_run_id = payload_run_id.strip()
                            last_activity_at = monotonic()
                    elif event_name == "agent" and payload.get("stream") == "assistant":
                        payload_session_key = str(payload.get("sessionKey", "")).strip()
                        if _session_key_matches(payload_session_key, session_key):
                            payload_run_id = payload.get("runId")
                            if isinstance(payload_run_id, str) and payload_run_id.strip():
                                observed_run_id = payload_run_id.strip()
                            text = extract_text_from_agent_stream_payload(payload)
                            if text:
                                latest_reply_text = _merge_reply_text(latest_reply_text, text)
                                last_activity_at = monotonic()
                                latest_chat_event = payload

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
                        auth = payload.get("auth") if isinstance(payload.get("auth"), dict) else {}
                        device_token = auth.get("deviceToken")
                        if isinstance(device_token, str) and device_token.strip():
                            store_device_auth_token(
                                state_dir=self._state_dir,
                                device_id=self._device_identity.device_id,
                                role="operator",
                                token=device_token.strip(),
                                scopes=["operator.admin"],
                            )
                        ws.send(
                            json.dumps(
                                {
                                    "type": "req",
                                    "id": chat_request_id,
                                    "method": "chat.send",
                                    "params": {
                                        "sessionKey": session_key,
                                        "message": message,
                                        "idempotencyKey": requested_run_id,
                                        "timeoutMs": timeout_ms,
                                    },
                                }
                            )
                        )
                        continue

                    if response_id == chat_request_id:
                        payload_run_id = payload.get("runId")
                        if isinstance(payload_run_id, str) and payload_run_id.strip():
                            observed_run_id = payload_run_id.strip()
                        status = str(payload.get("status", "")).lower()
                        if status in {"accepted", "started", "queued", "in_flight"}:
                            final_response = payload
                            last_activity_at = monotonic()
                            continue
                        if status in {"error", "failed"}:
                            raise OpenClawGatewayError(str(payload.get("summary", "OpenClaw chat failed")))
                        final_response = payload
                        reply_text = extract_text_from_response_payload(payload)
                        if reply_text:
                            latest_reply_text = _merge_reply_text(latest_reply_text, reply_text)
                            last_activity_at = monotonic()

                if final_chat_event is not None and (latest_reply_text or tool_events):
                    if last_activity_at is None:
                        last_activity_at = monotonic()

        if final_response is None and final_chat_event is None and not latest_reply_text and not tool_events:
            raise TimeoutError(f"Timed out waiting for OpenClaw response for session {session_key}")

        reply_text = extract_text_from_openclaw_message(
            final_chat_event.get("message") if final_chat_event else None
        )
        if not reply_text:
            reply_text = latest_reply_text or extract_text_from_response_payload(final_response)

        actions = extract_actions_from_tool_events(tool_events)
        structured_reply = extract_structured_reply_from_text(reply_text)
        if structured_reply is not None:
            structured_reply_text, structured_actions = structured_reply
            reply_text = structured_reply_text or reply_text
            actions = merge_actions(actions, structured_actions)
        return OpenClawChatResult(
            run_id=observed_run_id,
            session_key=session_key,
            reply_text=reply_text,
            actions=actions,
            final_response=final_response or {},
            final_chat_event=final_chat_event or latest_chat_event or {},
            tool_events=tool_events,
        )

    def _build_connect_params(self, *, nonce: str) -> dict[str, Any]:
        role = "operator"
        scopes = ["operator.admin"]
        client_id = "gateway-client"
        client_mode = "backend"
        platform_name = platform.system().lower()
        cached_device_token = None if self._token else load_device_auth_token(
            state_dir=self._state_dir,
            device_id=self._device_identity.device_id,
            role=role,
        )
        auth_token = self._token or cached_device_token
        auth: dict[str, str] | None = None
        if auth_token:
            auth = {"token": auth_token}
            if cached_device_token and not self._token:
                auth["deviceToken"] = cached_device_token

        signed_at_ms = int(time() * 1000)
        signature_payload = build_device_auth_payload_v3(
            device_id=self._device_identity.device_id,
            client_id=client_id,
            client_mode=client_mode,
            role=role,
            scopes=scopes,
            signed_at_ms=signed_at_ms,
            token=auth_token,
            nonce=nonce,
            platform=platform_name,
            device_family="raspberry-pi",
        )
        return {
            "minProtocol": 3,
            "maxProtocol": 3,
            "client": {
                "id": client_id,
                "displayName": "pi-voice-terminal",
                "version": self._client_version,
                "platform": platform_name,
                "deviceFamily": "raspberry-pi",
                "mode": client_mode,
            },
            "caps": ["tool-events"],
            "role": role,
            "scopes": scopes,
            "device": {
                "id": self._device_identity.device_id,
                "publicKey": public_key_raw_base64url_from_pem(
                    self._device_identity.public_key_pem
                ),
                "signature": sign_device_payload(
                    self._device_identity.private_key_pem,
                    signature_payload,
                ),
                "signedAt": signed_at_ms,
                "nonce": nonce,
            },
            **({"auth": auth} if auth else {}),
        }
