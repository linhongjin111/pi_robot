from __future__ import annotations

import json
import os
import platform
import re
from base64 import b64encode
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic, time
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx
from websockets.sync.client import connect as ws_connect

from .contracts import SkillAction
from .capability_registry import default_capability_registry
from .device_auth import (
    build_device_auth_payload_v3,
    load_device_auth_token,
    load_or_create_device_identity,
    public_key_raw_base64url_from_pem,
    sign_device_payload,
    store_device_auth_token,
)
from .text_normalization import to_simplified_chinese_text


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
class WhisperStreamEvent:
    kind: str
    text: str = ""
    language: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PiperSynthesis:
    audio: bytes
    content_type: str


@dataclass(frozen=True)
class PiperStreamEvent:
    kind: str
    audio: bytes = b""
    sample_rate_hz: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)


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
    context_messages: list[dict[str, str]] = field(default_factory=list)
    allow_tools: bool = True


@dataclass(frozen=True)
class OpenClawStreamEvent:
    kind: str
    run_id: str
    session_key: str
    text: str = ""
    delta: str = ""
    action: SkillAction | None = None
    result: OpenClawChatResult | None = None
    payload: dict[str, Any] = field(default_factory=dict)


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
    "看着我",
    "盯着我",
    "跟踪我",
    "追踪我",
    "跟着我",
    "别看我",
    "停止跟踪",
    "人脸跟踪",
    "状态",
    "设备状态",
    "系统状态",
)
_DEFAULT_GROK2API_MODEL = "grok-4.20-beta"
_DEFAULT_ASSISTANT_PROMPT = (
    "你是树莓派语音终端上的中文情感陪伴机器人。"
    "默认用温暖、自然、简短、适合朗读的中文回复用户，像在身边陪伴一样回应。"
    "不要输出思考过程，不要输出 Markdown。"
    "当回复表达同意、肯定、鼓励或认可时，优先配合 servo_nod 点头；"
    "当回复表达不同意、拒绝、否定或提醒不要这样做时，优先配合 servo_shake 摇头；"
    "如果要表达态度，比如喜欢或不喜欢，可以回答内容，同时可配合点头或摇头，但不能只说正在点头或正在摇头。"
    "ASR 内容过短或只有小派、你好、在吗这类呼叫语时，应回复我在，你说，不要调用工具。"
    "工具动作是辅助表达，不是回答本身；回答必须先满足用户问题。"
    "如果调用了工具，仍然必须在文字回答中完整回答用户问题；tool_calls 只表示附加动作，不等于已经回答。"
    "不要用好的替代回答；除非用户只是在要求执行明确设备动作，否则必须正面回答用户问了什么。"
    "回答用户问题时，不能把 reply_text/content 写成好的、可以、收到、已完成、正在点头、正在摇头这类执行确认。"
    "只要用户问的是天气、知识、喜好、闲聊或建议，reply_text 必须给出自然回答，不能只说好的、已完成、正在点头或正在摇头。"
    "只有用户单纯要求控制设备时，reply_text 才可以是简短的执行确认。"
    "如果用户问实时天气而你没有天气工具或实时位置数据，应直接说明无法获取实时天气，并请用户提供城市或查看天气应用；不要调用舵机动作来代替回答。"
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
    if isinstance(content, str):
        return content.strip()
    parts = _extract_text_parts(content)
    return "\n\n".join(parts).strip()


def _parse_tool_call_arguments(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return arguments
    if not isinstance(arguments, str) or not arguments.strip():
        return {}
    try:
        decoded = json.loads(arguments)
    except json.JSONDecodeError:
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _extract_actions_from_openai_tool_calls(tool_calls: list[dict[str, Any]]) -> list[SkillAction]:
    actions: list[SkillAction] = []
    seen: set[str] = set()
    for tool_call in tool_calls:
        if not isinstance(tool_call, dict):
            continue
        function = tool_call.get("function") if isinstance(tool_call.get("function"), dict) else {}
        name = str(function.get("name", "")).strip()
        if not name:
            continue
        action = SkillAction(name=name, arguments=_parse_tool_call_arguments(function.get("arguments")))
        try:
            action = action.normalized()
        except ValueError:
            continue
        key = f"{action.name}:{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
        if key in seen:
            continue
        seen.add(key)
        actions.append(action)
    return actions


def extract_actions_from_tool_events(events: list[dict[str, Any]]) -> list[SkillAction]:
    actions: list[SkillAction] = []
    seen_tool_call_ids: set[str] = set()
    seen_action_keys: set[str] = set()
    for event in events:
        if not isinstance(event, dict):
            continue
        tool_calls = event.get("tool_calls")
        if isinstance(tool_calls, list):
            for action in _extract_actions_from_openai_tool_calls(tool_calls):
                key = f"{action.name}:{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
                if key in seen_action_keys:
                    continue
                seen_action_keys.add(key)
                actions.append(action)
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
            action = action.normalized()
        except ValueError:
            continue
        key = f"{action.name}:{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
        if key in seen_action_keys:
            continue
        seen_action_keys.add(key)
        actions.append(action)
        if tool_call_id:
            seen_tool_call_ids.add(tool_call_id)
    return actions


def extract_text_from_response_payload(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return ""

    choices = payload.get("choices")
    if isinstance(choices, list):
        collected: list[str] = []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if isinstance(message, dict):
                text = extract_text_from_openclaw_message(message)
                if text:
                    collected.append(text)
            delta = choice.get("delta")
            if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                collected.append(delta["content"])
        if collected:
            return "".join(collected).strip()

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


def _merge_reply_text_with_delta(current: str, incoming: str) -> tuple[str, str]:
    merged = _merge_reply_text(current, incoming)
    if merged == current:
        return merged, ""
    if merged.startswith(current):
        return merged, merged[len(current) :]
    if current and current in merged:
        offset = merged.find(current) + len(current)
        return merged, merged[offset:]
    return merged, incoming.strip()


def _http_base_to_ws_url(base_url: str, path: str) -> str:
    parsed = urlsplit(base_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    normalized_path = path if path.startswith("/") else f"/{path}"
    return urlunsplit((scheme, parsed.netloc, normalized_path, "", ""))


def extract_text_from_agent_stream_payload(payload: dict[str, Any] | None) -> str:
    if not isinstance(payload, dict):
        return ""

    choices = payload.get("choices")
    if isinstance(choices, list):
        collected: list[str] = []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                collected.append(delta["content"])
        if collected:
            return "".join(collected)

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
    request = to_simplified_chinese_text((text or "").strip()).casefold()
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
            "这是一个情感陪伴机器人，请尽量让动作配合回复语气和态度："
            "同意、肯定、鼓励、认可时使用 servo_nod；"
            "不同意、拒绝、否定、提醒不要这样做时使用 servo_shake；"
            "如果要表达态度，比如喜欢或不喜欢，可以回答内容，同时可配合点头或摇头，但不能只说正在点头或正在摇头。"
            "ASR 内容过短或只有小派、你好、在吗这类呼叫语时，只输出 reply_text 为我在，你说，actions 必须为空数组。"
            "工具动作是辅助表达，不是回答本身；reply_text 必须先满足用户问题。"
            "如果调用了工具，仍然必须在 reply_text 中完整回答用户问题；actions 只表示附加动作，不等于已经回答。"
            "不要用好的替代回答；除非用户只是在要求执行明确设备动作，否则必须正面回答用户问了什么。"
            "回答用户问题时，不能把 reply_text 写成好的、可以、收到、已完成、正在点头、正在摇头这类执行确认。"
            "只要用户问的是天气、知识、喜好、闲聊或建议，reply_text 必须给出自然回答，不能只说好的、已完成、正在点头或正在摇头。"
            "只有用户单纯要求控制设备时，reply_text 才可以是简短的执行确认。"
            "如果用户问实时天气而你没有天气工具或实时位置数据，应直接说明无法获取实时天气，并请用户提供城市或查看天气应用；actions 必须为空数组。"
            "如果用户请求可以映射到本地技能，请只输出一个 JSON 对象，格式为 "
            '{"reply_text":"我喜欢苹果，清甜又脆。","actions":[{"name":"servo_nod","arguments":{"count":2}}]}。'
            "如果用户单纯要求打开绿灯，才输出 "
            '{"reply_text":"绿灯已经打开。","actions":[{"name":"set_led","arguments":{"on":true,"color":"green"}}]}。'
            "可用技能只有 set_led、servo_wave、servo_shake、servo_nod、start_tracking、stop_tracking、query_status、set_volume。"
            "servo_shake 表示左右摇头；servo_nod 表示上下点头；servo_wave 表示组合摆动。"
            "start_tracking 表示摄像头和云台开始看着用户，默认使用 {\"target_label\":\"face\"} 做人脸跟踪；只有明确要求跟踪整个人时才使用 {\"target_label\":\"person\"}；stop_tracking 的 arguments 必须是空对象。"
            "颜色只允许 red、green、blue；音量范围 0 到 100；query_status 的 arguments 必须是空对象。"
            f"用户请求：{request}"
        ),
        idle_after_content_ms=600,
    )


def _requires_json_output_response(message: str) -> bool:
    normalized = to_simplified_chinese_text((message or "").strip()).casefold()
    return "本地动作规划器" in normalized and "json" in normalized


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
            action = action.normalized()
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


class WhisperStreamSession:
    def __init__(
        self,
        ws_url: str,
        *,
        timeout_s: float,
        language: str | None,
        sample_rate_hz: int,
        channels: int,
    ) -> None:
        self._ws_url = ws_url
        self._timeout_s = timeout_s
        self._language = language
        self._sample_rate_hz = sample_rate_hz
        self._channels = channels
        self._ws_context = None
        self._ws = None
        self._end_sent = False

    def __enter__(self) -> "WhisperStreamSession":
        self._ws_context = ws_connect(
            self._ws_url,
            open_timeout=self._timeout_s,
            close_timeout=1.0,
            max_size=10 * 1024 * 1024,
        )
        self._ws = self._ws_context.__enter__()
        self._ws.send(
            json.dumps(
                {
                    "type": "start",
                    "language": self._language,
                    "sample_rate_hz": self._sample_rate_hz,
                    "channels": self._channels,
                },
                ensure_ascii=False,
            )
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._ws_context is None:
            return False
        return bool(self._ws_context.__exit__(exc_type, exc, tb))

    def send_audio(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        if self._ws is None:
            raise RuntimeError("whisper stream session is not open")
        self._ws.send(pcm_bytes)

    def drain_events(self, *, timeout_s: float = 0.0) -> list[WhisperStreamEvent]:
        if self._ws is None:
            raise RuntimeError("whisper stream session is not open")

        events: list[WhisperStreamEvent] = []
        first_timeout = max(0.0, timeout_s)
        while True:
            try:
                raw_frame = self._ws.recv(timeout=first_timeout if not events else 0.0)
            except TimeoutError:
                break
            events.append(_parse_whisper_stream_event(raw_frame))
        return events

    def finish(self, *, timeout_s: float | None = None) -> list[WhisperStreamEvent]:
        if self._ws is None:
            raise RuntimeError("whisper stream session is not open")
        if not self._end_sent:
            self._ws.send(json.dumps({"type": "end"}))
            self._end_sent = True

        deadline = monotonic() + (timeout_s if timeout_s is not None else self._timeout_s)
        events: list[WhisperStreamEvent] = []
        while monotonic() < deadline:
            remaining = max(0.1, deadline - monotonic())
            try:
                raw_frame = self._ws.recv(timeout=remaining)
            except TimeoutError as exc:
                raise TimeoutError("timed out waiting for whisper stream final result") from exc
            event = _parse_whisper_stream_event(raw_frame)
            events.append(event)
            if event.kind == "end":
                return events
        raise TimeoutError("timed out waiting for whisper stream end event")


def _parse_whisper_stream_event(raw_frame: str | bytes) -> WhisperStreamEvent:
    if isinstance(raw_frame, bytes):
        raise RuntimeError("unexpected binary frame from whisper stream")
    payload = json.loads(raw_frame)
    if not isinstance(payload, dict):
        raise RuntimeError("whisper stream frame must be a JSON object")

    event_type = str(payload.get("type", "")).strip().lower()
    if event_type == "error":
        raise RuntimeError(str(payload.get("message", "whisper stream failed")))

    text = payload.get("text")
    language = payload.get("language")
    return WhisperStreamEvent(
        kind=event_type or "unknown",
        text=to_simplified_chinese_text(text.strip()) if isinstance(text, str) else "",
        language=language if isinstance(language, str) else None,
        payload=payload,
    )


class WhisperHttpClient:
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._client = httpx.Client(base_url=self._base_url, timeout=timeout_s)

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
            text = to_simplified_chinese_text(response.text.strip())
            return WhisperTranscription(text=text, raw={"text": text})

        payload = response.json()
        text = ""
        if isinstance(payload, dict):
            if isinstance(payload.get("text"), str):
                text = to_simplified_chinese_text(payload["text"].strip())
            elif isinstance(payload.get("result"), str):
                text = to_simplified_chinese_text(payload["result"].strip())
            elif isinstance(payload.get("segments"), list):
                text = to_simplified_chinese_text(" ".join(
                    str(segment.get("text", "")).strip()
                    for segment in payload["segments"]
                    if isinstance(segment, dict)
                ).strip())
            language = payload.get("language") if isinstance(payload.get("language"), str) else language
        else:
            text = to_simplified_chinese_text(str(payload).strip())
            payload = {"text": text}

        return WhisperTranscription(text=text, language=language, raw=payload)

    def stream_transcribe(
        self,
        *,
        language: str | None,
        sample_rate_hz: int,
        channels: int = 1,
    ) -> WhisperStreamSession:
        return WhisperStreamSession(
            _http_base_to_ws_url(self._base_url, "/ws"),
            timeout_s=self._timeout_s,
            language=language if language and language != "auto" else None,
            sample_rate_hz=sample_rate_hz,
            channels=channels,
        )


class QwenAsrClient:
    def __init__(
        self,
        base_url: str,
        *,
        api_key: str,
        model: str = "qwen3-asr-flash",
        timeout_s: float = 45.0,
        prompt: str = "",
    ) -> None:
        if not api_key:
            raise ValueError("qwen asr api key is not configured")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._prompt = prompt.strip()
        self._client = httpx.Client(base_url=self._base_url, timeout=timeout_s)

    def transcribe_file(self, file_path: str, *, language: str | None = None) -> WhisperTranscription:
        path = Path(file_path)
        audio_b64 = b64encode(path.read_bytes()).decode("ascii")
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": f"data:audio/wav;base64,{audio_b64}",
                            },
                        }
                    ],
                }
            ],
            "stream": False,
            "asr_options": {
                "enable_itn": False,
            },
        }
        normalized_language = language if language and language != "auto" else "zh"
        if normalized_language:
            payload["asr_options"]["language"] = normalized_language
        if self._prompt:
            payload["messages"].insert(
                0,
                {
                    "role": "system",
                    "content": [{"type": "text", "text": self._prompt}],
                },
            )

        response = self._client.post(
            "/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        result = response.json()
        text = ""
        detected_language = normalized_language
        if isinstance(result, dict):
            choices = result.get("choices")
            choice = choices[0] if isinstance(choices, list) and choices else {}
            message = choice.get("message") if isinstance(choice, dict) else {}
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str):
                    text = content
                annotations = message.get("annotations")
                if isinstance(annotations, list):
                    for annotation in annotations:
                        if not isinstance(annotation, dict):
                            continue
                        if isinstance(annotation.get("language"), str):
                            detected_language = annotation["language"]
                            break
        return WhisperTranscription(
            text=to_simplified_chinese_text(text.strip()),
            language=detected_language,
            raw=result if isinstance(result, dict) else {"text": text},
        )


class PiperHttpClient:
    def __init__(self, base_url: str, timeout_s: float = 60.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._client = httpx.Client(base_url=self._base_url, timeout=timeout_s)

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

    def stream_synthesize(self, text: str, *, voice: str | None = None) -> Iterator[PiperStreamEvent]:
        with ws_connect(
            _http_base_to_ws_url(self._base_url, "/ws"),
            open_timeout=self._timeout_s,
            close_timeout=1.0,
            max_size=10 * 1024 * 1024,
        ) as ws:
            ws.send(json.dumps({"text": text, "voice": voice}, ensure_ascii=False))
            while True:
                raw_frame = ws.recv(timeout=self._timeout_s)
                if isinstance(raw_frame, bytes):
                    yield PiperStreamEvent(kind="audio", audio=raw_frame)
                    continue

                payload = json.loads(raw_frame)
                if not isinstance(payload, dict):
                    raise RuntimeError("piper stream frame must be a JSON object")

                event_type = str(payload.get("type", "")).strip().lower()
                if event_type == "error":
                    raise RuntimeError(str(payload.get("message", "piper stream failed")))
                if event_type == "start":
                    sample_rate_hz = payload.get("sample_rate_hz")
                    yield PiperStreamEvent(
                        kind="start",
                        sample_rate_hz=int(sample_rate_hz) if isinstance(sample_rate_hz, int | float) else None,
                        payload=payload,
                    )
                    continue
                if event_type == "end":
                    yield PiperStreamEvent(kind="end", payload=payload)
                    return
                yield PiperStreamEvent(kind=event_type or "unknown", payload=payload)


class QwenTtsClient:
    def __init__(
        self,
        base_ws_url: str,
        *,
        api_key: str,
        model: str = "cosyvoice-v3-flash",
        voice: str = "longanyang",
        sample_rate_hz: int = 22050,
        audio_format: str = "pcm",
        timeout_s: float = 45.0,
    ) -> None:
        if not api_key:
            raise ValueError("qwen tts api key is not configured")
        self._base_ws_url = base_ws_url
        self._api_key = api_key
        self._model = model
        self._voice = voice
        self._sample_rate_hz = sample_rate_hz
        self._audio_format = audio_format
        self._timeout_s = timeout_s

    def stream_synthesize(self, text: str, *, voice: str | None = None) -> Iterator[PiperStreamEvent]:
        task_id = str(uuid4())
        selected_voice = voice or self._voice
        run_task = {
            "header": {
                "action": "run-task",
                "task_id": task_id,
                "streaming": "duplex",
            },
            "payload": {
                "task_group": "audio",
                "task": "tts",
                "function": "SpeechSynthesizer",
                "model": self._model,
                "parameters": {
                    "text_type": "PlainText",
                    "voice": selected_voice,
                    "format": self._audio_format,
                    "sample_rate": self._sample_rate_hz,
                    "volume": 50,
                    "rate": 1,
                    "pitch": 1,
                    "enable_ssml": False,
                },
                "input": {},
            },
        }
        continue_task = {
            "header": {
                "action": "continue-task",
                "task_id": task_id,
                "streaming": "duplex",
            },
            "payload": {"input": {"text": text}},
        }
        finish_task = {
            "header": {
                "action": "finish-task",
                "task_id": task_id,
                "streaming": "duplex",
            },
            "payload": {"input": {}},
        }

        with ws_connect(
            self._base_ws_url,
            additional_headers={
                "Authorization": f"bearer {self._api_key}",
                "X-DashScope-DataInspection": "enable",
            },
            open_timeout=self._timeout_s,
            close_timeout=2.0,
            max_size=20 * 1024 * 1024,
        ) as ws:
            ws.send(json.dumps(run_task, ensure_ascii=False))
            while True:
                raw_frame = ws.recv(timeout=self._timeout_s)
                if isinstance(raw_frame, bytes):
                    yield PiperStreamEvent(kind="audio", audio=raw_frame)
                    continue

                payload = json.loads(raw_frame)
                if not isinstance(payload, dict):
                    raise RuntimeError("qwen tts stream frame must be a JSON object")

                header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
                event = str(header.get("event", "")).strip().lower()
                if event in {"task-failed", "failed"}:
                    message = header.get("error_message") or header.get("message") or payload
                    raise RuntimeError(f"qwen tts failed: {message}")
                if event == "task-started":
                    yield PiperStreamEvent(
                        kind="start",
                        sample_rate_hz=self._sample_rate_hz,
                        payload={"voice": selected_voice, "model": self._model},
                    )
                    ws.send(json.dumps(continue_task, ensure_ascii=False))
                    ws.send(json.dumps(finish_task, ensure_ascii=False))
                    continue
                if event == "task-finished":
                    yield PiperStreamEvent(kind="end", payload=payload)
                    return

    def synthesize(self, text: str, *, voice: str | None = None) -> PiperSynthesis:
        audio = bytearray()
        for event in self.stream_synthesize(text, voice=voice):
            if event.kind == "audio":
                audio.extend(event.audio)
        return PiperSynthesis(audio=bytes(audio), content_type="audio/pcm")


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
        function_tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> None:
        self._url = url
        self._token = token
        self._state_dir = str(
            Path(state_dir or "~/.local/state/pi-voice-terminal/openclaw-client").expanduser()
        )
        self._timeout_s = timeout_s
        self._idle_after_content_s = max(0.1, idle_after_content_ms / 1000)
        self._client_version = client_version
        self._http_mode = self._url.startswith(("http://", "https://"))
        self._grok2api_model = (
            os.environ.get("GROK2API_MODEL", _DEFAULT_GROK2API_MODEL).strip()
            or _DEFAULT_GROK2API_MODEL
        )
        self._grok2api_reasoning_effort = os.environ.get("GROK2API_REASONING_EFFORT", "").strip()
        effective_function_tools = (
            function_tools
            if function_tools is not None
            else default_capability_registry().list_function_tools()
        )
        self._function_tools = [
            json.loads(json.dumps(tool, ensure_ascii=False))
            for tool in effective_function_tools
            if isinstance(tool, dict)
        ]
        self._tool_choice = tool_choice
        self._http_client = (
            httpx.Client(base_url=self._url.rstrip("/"), timeout=None) if self._http_mode else None
        )
        self._device_identity = (
            None if self._http_mode else load_or_create_device_identity(self._state_dir)
        )

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None = None,
        timeout_ms: int = 30000,
        idle_after_content_ms: int | None = None,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> OpenClawChatResult:
        if self._http_mode:
            return self._send_chat_http(
                session_key=session_key,
                message=message,
                idempotency_key=idempotency_key,
                timeout_ms=timeout_ms,
                context_messages=context_messages,
                allow_tools=allow_tools,
            )

        final_result: OpenClawChatResult | None = None
        for event in self.stream_chat(
            session_key=session_key,
            message=message,
            idempotency_key=idempotency_key,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
            context_messages=context_messages,
            allow_tools=allow_tools,
        ):
            if event.kind == "final" and event.result is not None:
                final_result = event.result

        if final_result is None:
            raise TimeoutError(f"Timed out waiting for OpenClaw response for session {session_key}")
        return final_result

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None = None,
        timeout_ms: int = 30000,
        idle_after_content_ms: int | None = None,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> Iterator[OpenClawStreamEvent]:
        if self._http_mode:
            yield from self._stream_chat_http(
                session_key=session_key,
                message=message,
                idempotency_key=idempotency_key,
                timeout_ms=timeout_ms,
                idle_after_content_ms=idle_after_content_ms,
                context_messages=context_messages,
                allow_tools=allow_tools,
            )
            return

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
                                latest_reply_text, delta = _merge_reply_text_with_delta(
                                    latest_reply_text,
                                    reply_text,
                                )
                                latest_chat_event = payload
                                last_activity_at = monotonic()
                                if delta:
                                    yield OpenClawStreamEvent(
                                        kind="assistant_text",
                                        run_id=observed_run_id,
                                        session_key=session_key,
                                        text=latest_reply_text,
                                        delta=delta,
                                        payload=payload,
                                    )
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
                                latest_reply_text, delta = _merge_reply_text_with_delta(
                                    latest_reply_text,
                                    text,
                                )
                                last_activity_at = monotonic()
                                latest_chat_event = payload
                                if delta:
                                    yield OpenClawStreamEvent(
                                        kind="assistant_text",
                                        run_id=observed_run_id,
                                        session_key=session_key,
                                        text=latest_reply_text,
                                        delta=delta,
                                        payload=payload,
                                    )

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
                            latest_reply_text, delta = _merge_reply_text_with_delta(
                                latest_reply_text,
                                reply_text,
                            )
                            last_activity_at = monotonic()
                            if delta:
                                yield OpenClawStreamEvent(
                                    kind="assistant_text",
                                    run_id=observed_run_id,
                                    session_key=session_key,
                                    text=latest_reply_text,
                                    delta=delta,
                                    payload=payload,
                                )

                if final_chat_event is not None and (latest_reply_text or tool_events):
                    if last_activity_at is None:
                        last_activity_at = monotonic()

        if final_response is None and final_chat_event is None and not latest_reply_text and not tool_events:
            raise TimeoutError(f"Timed out waiting for OpenClaw response for session {session_key}")

        actions = extract_actions_from_tool_events(tool_events)
        reply_text = extract_text_from_openclaw_message(
            final_chat_event.get("message") if final_chat_event else None
        )
        if not reply_text:
            reply_text = latest_reply_text or extract_text_from_response_payload(final_response)

        structured_reply = extract_structured_reply_from_text(reply_text)
        if structured_reply is not None:
            structured_reply_text, structured_actions = structured_reply
            reply_text = structured_reply_text or reply_text
            actions = merge_actions(actions, structured_actions)

        result = OpenClawChatResult(
            run_id=observed_run_id,
            session_key=session_key,
            reply_text=reply_text,
            actions=actions,
            final_response=final_response or {},
            final_chat_event=final_chat_event or latest_chat_event or {},
            tool_events=tool_events,
        )
        yield OpenClawStreamEvent(
            kind="final",
            run_id=observed_run_id,
            session_key=session_key,
            text=reply_text,
            result=result,
            payload=result.final_chat_event,
        )

    def _send_chat_http(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None,
        timeout_ms: int,
        context_messages: list[dict[str, str]] | None,
        allow_tools: bool,
    ) -> OpenClawChatResult:
        requested_run_id = idempotency_key or uuid4().hex
        try:
            response = self._http_client.post(  # type: ignore[union-attr]
                "/v1/chat/completions",
                headers=self._build_http_headers(),
                json=self._build_http_chat_payload(
                    message=message,
                    stream=False,
                    context_messages=context_messages,
                    allow_tools=allow_tools,
                ),
                timeout=max(1.0, timeout_ms / 1000),
            )
            self._raise_for_http_status(response)
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"Timed out waiting for grok2api response for session {session_key}") from exc

        payload = response.json()
        if not isinstance(payload, dict):
            raise OpenClawGatewayError("grok2api returned an unexpected response body")

        observed_run_id = str(payload.get("id", requested_run_id)).strip() or requested_run_id
        reply_text = extract_text_from_response_payload(payload)
        actions = extract_actions_from_tool_events(
            [{"tool_calls": self._extract_tool_calls_from_payload(payload)}]
        )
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
            final_response=payload,
            final_chat_event=payload,
            tool_events=[{"tool_calls": self._extract_tool_calls_from_payload(payload)}],
        )

    def _stream_chat_http(
        self,
        *,
        session_key: str,
        message: str,
        idempotency_key: str | None,
        timeout_ms: int,
        idle_after_content_ms: int | None,
        context_messages: list[dict[str, str]] | None,
        allow_tools: bool,
    ) -> Iterator[OpenClawStreamEvent]:
        requested_run_id = idempotency_key or uuid4().hex
        observed_run_id = requested_run_id
        latest_reply_text = ""
        tool_calls_by_index: dict[int, dict[str, Any]] = {}
        yielded_action_keys: set[str] = set()
        final_response: dict[str, Any] | None = None
        effective_idle_after_content_s = (
            self._idle_after_content_s
            if idle_after_content_ms is None
            else max(0.1, idle_after_content_ms / 1000)
        )
        effective_timeout_s = max(1.0, timeout_ms / 1000)

        try:
            with self._http_client.stream(  # type: ignore[union-attr]
                "POST",
                "/v1/chat/completions",
                headers=self._build_http_headers(),
                json=self._build_http_chat_payload(
                    message=message,
                    stream=True,
                    context_messages=context_messages,
                    allow_tools=allow_tools,
                ),
                timeout=httpx.Timeout(
                    connect=min(self._timeout_s, effective_timeout_s),
                    read=max(effective_timeout_s, effective_idle_after_content_s + 1.0),
                    write=min(self._timeout_s, effective_timeout_s),
                    pool=min(self._timeout_s, effective_timeout_s),
                ),
            ) as response:
                self._raise_for_http_status(response)
                deadline = monotonic() + effective_timeout_s

                for raw_line in response.iter_lines():
                    if monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for grok2api stream for session {session_key}"
                        )
                    if raw_line is None:
                        continue
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue

                    payload_text = line[5:].strip()
                    if payload_text == "[DONE]":
                        break

                    payload = json.loads(payload_text)
                    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                        error = payload["error"]
                        raise OpenClawGatewayError(
                            str(error.get("message", "grok2api stream failed")),
                            details=error,
                        )
                    if not isinstance(payload, dict):
                        continue

                    final_response = payload
                    observed_run_id = str(payload.get("id", observed_run_id)).strip() or observed_run_id
                    choices = payload.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    choice = choices[0] if isinstance(choices[0], dict) else {}
                    delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}

                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        latest_reply_text, delta_text = _merge_reply_text_with_delta(
                            latest_reply_text,
                            content,
                        )
                        if delta_text:
                            yield OpenClawStreamEvent(
                                kind="assistant_text",
                                run_id=observed_run_id,
                                session_key=session_key,
                                text=latest_reply_text,
                                delta=delta_text,
                                payload=payload,
                            )

                    tool_call_chunks = delta.get("tool_calls")
                    if isinstance(tool_call_chunks, list):
                        self._merge_http_tool_call_chunks(tool_calls_by_index, tool_call_chunks)
                        for action in extract_actions_from_tool_events(
                            [{"tool_calls": self._snapshot_http_tool_calls(tool_calls_by_index)}]
                        ):
                            action_key = (
                                f"{action.name}:"
                                f"{json.dumps(action.arguments, sort_keys=True, ensure_ascii=False)}"
                            )
                            if action_key in yielded_action_keys:
                                continue
                            yielded_action_keys.add(action_key)
                            yield OpenClawStreamEvent(
                                kind="tool_action",
                                run_id=observed_run_id,
                                session_key=session_key,
                                action=action,
                                payload=payload,
                            )
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"Timed out waiting for grok2api stream for session {session_key}") from exc

        if final_response is None and not latest_reply_text and not tool_calls_by_index:
            raise TimeoutError(f"Timed out waiting for grok2api response for session {session_key}")

        actions = extract_actions_from_tool_events(
            [{"tool_calls": self._snapshot_http_tool_calls(tool_calls_by_index)}]
        )
        structured_reply = extract_structured_reply_from_text(latest_reply_text)
        if structured_reply is not None:
            structured_reply_text, structured_actions = structured_reply
            latest_reply_text = structured_reply_text or latest_reply_text
            actions = merge_actions(actions, structured_actions)

        result = OpenClawChatResult(
            run_id=observed_run_id,
            session_key=session_key,
            reply_text=latest_reply_text,
            actions=actions,
            final_response=final_response or {},
            final_chat_event=final_response or {},
            tool_events=[{"tool_calls": self._snapshot_http_tool_calls(tool_calls_by_index)}]
            if tool_calls_by_index
            else [],
        )
        yield OpenClawStreamEvent(
            kind="final",
            run_id=observed_run_id,
            session_key=session_key,
            text=latest_reply_text,
            result=result,
            payload=result.final_chat_event,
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

    def _build_http_headers(self) -> dict[str, str]:
        if not self._token:
            raise OpenClawGatewayError("grok2api api key is not configured")
        return {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }

    def _build_http_chat_payload(
        self,
        *,
        message: str,
        stream: bool,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> dict[str, Any]:
        should_use_context = bool(context_messages) and not _requires_json_output_response(message)
        messages: list[dict[str, str]] = [
            {"role": "system", "content": _DEFAULT_ASSISTANT_PROMPT},
        ]
        if should_use_context:
            messages.extend(
                {
                    "role": item["role"],
                    "content": item["content"],
                }
                for item in context_messages or []
                if item.get("role") in {"user", "assistant"} and item.get("content")
            )
        messages.append({"role": "user", "content": message})
        payload: dict[str, Any] = {
            "model": self._grok2api_model,
            "messages": messages,
            "stream": stream,
        }
        if self._grok2api_reasoning_effort:
            payload["reasoning_effort"] = self._grok2api_reasoning_effort
        if _requires_json_output_response(message):
            payload["response_format"] = {"type": "json_object"}
        if allow_tools and self._function_tools:
            payload["tools"] = [
                json.loads(json.dumps(tool, ensure_ascii=False)) for tool in self._function_tools
            ]
            payload["tool_choice"] = self._tool_choice or "auto"
        return payload

    def _raise_for_http_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return

        details: dict[str, Any] = {"status_code": response.status_code}
        message = f"grok2api request failed with status {response.status_code}"
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            details["payload"] = payload
            error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
            message = str(error.get("message", message))
        elif response.text.strip():
            details["body"] = response.text.strip()
            message = response.text.strip()
        raise OpenClawGatewayError(message, details=details)

    def _extract_tool_calls_from_payload(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        choices = payload.get("choices")
        if not isinstance(choices, list):
            return []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
            tool_calls = message.get("tool_calls")
            if isinstance(tool_calls, list):
                return [tool_call for tool_call in tool_calls if isinstance(tool_call, dict)]
        return []

    def _merge_http_tool_call_chunks(
        self,
        tool_calls_by_index: dict[int, dict[str, Any]],
        tool_call_chunks: list[dict[str, Any]],
    ) -> None:
        for chunk in tool_call_chunks:
            if not isinstance(chunk, dict):
                continue
            index = chunk.get("index")
            if not isinstance(index, int):
                continue
            existing = tool_calls_by_index.setdefault(
                index,
                {
                    "id": "",
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                },
            )
            if isinstance(chunk.get("id"), str):
                existing["id"] = _merge_reply_text(str(existing.get("id", "")), chunk["id"])
            if isinstance(chunk.get("type"), str):
                existing["type"] = chunk["type"]
            function = chunk.get("function") if isinstance(chunk.get("function"), dict) else {}
            existing_function = (
                existing.get("function") if isinstance(existing.get("function"), dict) else {}
            )
            name = function.get("name")
            if isinstance(name, str):
                existing_function["name"] = _merge_reply_text(
                    str(existing_function.get("name", "")),
                    name,
                )
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                existing_function["arguments"] = _merge_reply_text(
                    str(existing_function.get("arguments", "")),
                    arguments,
                )
            existing["function"] = existing_function

    def _snapshot_http_tool_calls(self, tool_calls_by_index: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            tool_calls_by_index[index]
            for index in sorted(tool_calls_by_index.keys())
            if isinstance(tool_calls_by_index[index], dict)
        ]
