import json
from pathlib import Path

import pi_voice_terminal.core.clients as clients_module
from pi_voice_terminal.core.clients import (
    OpenClawGatewayClient,
    PiperHttpClient,
    QwenAsrClient,
    QwenTtsClient,
    WhisperHttpClient,
    build_openclaw_chat_request,
    extract_actions_from_tool_events,
    extract_text_from_agent_stream_payload,
    extract_text_from_openclaw_message,
    extract_text_from_response_payload,
    extract_structured_reply_from_text,
    sanitize_spoken_reply_text,
)
from pi_voice_terminal.core.config import EndpointConfig
from pi_voice_terminal.core.envelopes import (
    ActionResultEnvelope,
    CaptureRequestEnvelope,
    DialogChunkEnvelope,
    DialogReplyEnvelope,
    DialogRequestEnvelope,
    FocusEventEnvelope,
    ToolCallEnvelope,
    TtsRequestEnvelope,
)


def test_extract_text_from_openclaw_message() -> None:
    message = {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "第一句"},
            {"type": "output_text", "text": "第二句"},
        ],
    }

    assert extract_text_from_openclaw_message(message) == "第一句\n\n第二句"


def test_runtime_envelopes_round_trip_with_streaming_fields() -> None:
    capture = CaptureRequestEnvelope(
        session_id="s1",
        created_at_ms=1,
        session_started_at_ms=1,
        trigger="wake_word_sherpa_onnx",
        language="zh",
        prebuffer_source_file="/tmp/wake.wav",
        interrupt_playback=True,
        wake_ack_text="我在，请讲",
    )
    assert CaptureRequestEnvelope.from_json(capture.to_json()) == capture

    dialog_request = DialogRequestEnvelope(
        session_id="s1",
        text="打开绿灯",
        created_at_ms=2,
        session_started_at_ms=1,
        route_type="llm_structured",
        gateway_message="用户请求：打开绿灯",
        idle_after_content_ms=600,
        trigger="wake_word_inline",
        language="zh",
        allow_tools=False,
    )
    assert DialogRequestEnvelope.from_json(dialog_request.to_json()) == dialog_request

    dialog_chunk = DialogChunkEnvelope(
        session_id="s1",
        text="好的，",
        created_at_ms=3,
        session_started_at_ms=1,
        chunk_index=1,
        is_final_chunk=False,
        run_id="run-1",
    )
    assert DialogChunkEnvelope.from_json(dialog_chunk.to_json()) == dialog_chunk

    tool_call = ToolCallEnvelope(
        session_id="s1",
        created_at_ms=4,
        session_started_at_ms=1,
        actions=[{"name": "set_led", "arguments": {"on": True, "color": "green"}}],
    )
    parsed_tool_call = ToolCallEnvelope.from_json(tool_call.to_json())
    assert parsed_tool_call == tool_call
    assert parsed_tool_call.parsed_actions()[0].name == "set_led"

    tts_request = TtsRequestEnvelope(
        session_id="s1",
        text="好的，已打开绿灯。",
        created_at_ms=5,
        session_started_at_ms=1,
        is_final_chunk=False,
    )
    assert TtsRequestEnvelope.from_json(tts_request.to_json()) == tts_request


def test_extract_actions_from_tool_events_filters_supported_actions() -> None:
    events = [
        {
            "stream": "tool",
            "data": {
                "phase": "start",
                "name": "set_led",
                "toolCallId": "call-1",
                "args": {"on": True},
            },
        },
        {
            "stream": "tool",
            "data": {
                "phase": "start",
                "name": "unsupported",
                "toolCallId": "call-2",
                "args": {},
            },
        },
    ]

    actions = extract_actions_from_tool_events(events)
    assert len(actions) == 1
    assert actions[0].name == "set_led"
    assert actions[0].arguments == {"on": True}


def test_extract_text_from_response_payload_uses_payloads_and_output() -> None:
    payload = {"payloads": [{"text": "你好"}, {"text": "世界"}]}
    assert extract_text_from_response_payload(payload) == "你好\n\n世界"

    response_output_payload = {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "来自 output"}],
            }
        ]
    }
    assert extract_text_from_response_payload(response_output_payload) == "来自 output"


def test_extract_text_from_agent_stream_payload_prefers_data_text() -> None:
    payload = {
        "stream": "assistant",
        "data": {"text": "你好，这里是助手回复。"},
    }

    assert extract_text_from_agent_stream_payload(payload) == "你好，这里是助手回复。"


def test_extract_structured_reply_from_text_returns_reply_and_actions() -> None:
    payload = """
    ```json
    {
      "reply_text": "好的，已打开绿灯。",
      "actions": [
        {
          "name": "set_led",
          "arguments": {
            "on": true,
            "color": "green"
          }
        }
      ]
    }
    ```
    """

    reply = extract_structured_reply_from_text(payload)
    assert reply is not None
    reply_text, actions = reply
    assert reply_text == "好的，已打开绿灯。"
    assert [action.name for action in actions] == ["set_led"]
    assert actions[0].arguments == {"on": True, "color": "green"}


def test_sanitize_spoken_reply_text_prefers_final_reply_and_strips_think_block() -> None:
    payload = """
    <think>
    先分析用户想法。
    </think>
    最终回答：好的，已帮你打开绿灯。
    """

    assert sanitize_spoken_reply_text(payload) == "好的，已帮你打开绿灯。"


def test_sanitize_spoken_reply_text_returns_structured_reply_text() -> None:
    payload = """
    思考：先调用技能。
    {"reply_text":"好的，已打开蓝灯。","actions":[{"name":"set_led","arguments":{"on":true,"color":"blue"}}]}
    """

    assert sanitize_spoken_reply_text(payload) == "好的，已打开蓝灯。"


def test_build_openclaw_chat_request_wraps_action_request_in_json_contract() -> None:
    request = build_openclaw_chat_request("打开绿灯")

    assert "用户请求：打开绿灯" in request.message
    assert '"reply_text"' in request.message
    assert '"actions"' in request.message
    assert "set_led" in request.message
    assert request.idle_after_content_ms == 600


def test_build_openclaw_chat_request_keeps_free_chat_natural() -> None:
    request = build_openclaw_chat_request("你是谁")

    assert request.message == "你是谁"
    assert request.idle_after_content_ms == 1800


def test_build_openclaw_chat_request_detects_traditional_chinese_action_request() -> None:
    request = build_openclaw_chat_request("大開紅色的燈")

    assert request.message != "大開紅色的燈"
    assert "set_led" in request.message
    assert "用户请求：大開紅色的燈" in request.message
    assert request.idle_after_content_ms == 600


def test_send_chat_handles_device_auth_and_agent_session_events(
    tmp_path: Path, monkeypatch
) -> None:
    class FakeUuid:
        def __init__(self, value: str) -> None:
            self.hex = value

    class FakeWebSocket:
        def __init__(self) -> None:
            self._frames = [
                {
                    "type": "event",
                    "event": "connect.challenge",
                    "payload": {"nonce": "nonce-1"},
                },
                {
                    "type": "res",
                    "id": "connect-req",
                    "ok": True,
                    "payload": {"auth": {"deviceToken": "device-token-1"}},
                },
                {
                    "type": "res",
                    "id": "chat-req",
                    "ok": True,
                    "payload": {"status": "started", "runId": "root-run"},
                },
                {
                    "type": "event",
                    "event": "chat",
                    "payload": {
                        "state": "final",
                        "runId": "root-run",
                        "sessionKey": "assistant:s1",
                    },
                },
                {
                    "type": "event",
                    "event": "agent",
                    "payload": {
                        "stream": "tool",
                        "runId": "agent-run",
                        "sessionKey": "agent:main:assistant:s1",
                        "data": {
                            "phase": "start",
                            "name": "set_led",
                            "toolCallId": "tool-1",
                            "args": {"on": True, "color": "green"},
                        },
                    },
                },
                {
                    "type": "event",
                    "event": "agent",
                    "payload": {
                        "stream": "assistant",
                        "runId": "agent-run",
                        "sessionKey": "agent:main:assistant:s1",
                        "data": {"text": "好的，绿灯"},
                    },
                },
                {
                    "type": "event",
                    "event": "agent",
                    "payload": {
                        "stream": "assistant",
                        "runId": "agent-run",
                        "sessionKey": "agent:main:assistant:s1",
                        "data": {"text": "绿灯已经打开。"},
                    },
                },
            ]
            self.sent: list[object] = []

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str:
            del timeout
            if not self._frames:
                raise TimeoutError
            return json.dumps(self._frames.pop(0), ensure_ascii=False)

        def send(self, payload: str | bytes) -> None:
            if isinstance(payload, bytes):
                self.sent.append(payload)
            else:
                self.sent.append(json.loads(payload))

    fake_ws = FakeWebSocket()
    uuid_values = iter([FakeUuid("chat-req"), FakeUuid("connect-req")])

    monkeypatch.setattr(clients_module, "ws_connect", lambda *args, **kwargs: fake_ws)
    monkeypatch.setattr(clients_module, "uuid4", lambda: next(uuid_values))

    client = OpenClawGatewayClient(
        "ws://127.0.0.1:18789",
        token="gateway-token",
        state_dir=str(tmp_path),
    )

    result = client.send_chat(
        session_key="assistant:s1",
        message="打开绿灯",
        idempotency_key="idem-1",
        timeout_ms=1000,
    )

    assert result.run_id == "agent-run"
    assert result.reply_text == "好的，绿灯已经打开。"
    assert [action.name for action in result.actions] == ["set_led"]
    assert result.actions[0].arguments == {"on": True, "color": "green"}
    assert fake_ws.sent[0]["method"] == "connect"
    assert fake_ws.sent[0]["params"]["device"]["nonce"] == "nonce-1"
    assert fake_ws.sent[1] == {
        "type": "req",
        "id": "chat-req",
        "method": "chat.send",
        "params": {
            "sessionKey": "assistant:s1",
            "message": "打开绿灯",
            "idempotencyKey": "idem-1",
            "timeoutMs": 1000,
        },
    }


def test_stream_chat_yields_incremental_assistant_text_and_final_result(
    tmp_path: Path, monkeypatch
) -> None:
    class FakeUuid:
        def __init__(self, value: str) -> None:
            self.hex = value

    class FakeWebSocket:
        def __init__(self) -> None:
            self._frames = [
                {
                    "type": "event",
                    "event": "connect.challenge",
                    "payload": {"nonce": "nonce-1"},
                },
                {
                    "type": "res",
                    "id": "connect-req",
                    "ok": True,
                    "payload": {"auth": {"deviceToken": "device-token-1"}},
                },
                {
                    "type": "res",
                    "id": "chat-req",
                    "ok": True,
                    "payload": {"status": "started", "runId": "root-run"},
                },
                {
                    "type": "event",
                    "event": "agent",
                    "payload": {
                        "stream": "assistant",
                        "runId": "agent-run",
                        "sessionKey": "agent:main:assistant:s1",
                        "data": {"text": "你好"},
                    },
                },
                {
                    "type": "event",
                    "event": "agent",
                    "payload": {
                        "stream": "assistant",
                        "runId": "agent-run",
                        "sessionKey": "agent:main:assistant:s1",
                        "data": {"text": "你好，世界"},
                    },
                },
                {
                    "type": "event",
                    "event": "chat",
                    "payload": {
                        "state": "final",
                        "runId": "agent-run",
                        "sessionKey": "assistant:s1",
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "text", "text": "你好，世界"}],
                        },
                    },
                },
            ]

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str:
            del timeout
            if not self._frames:
                raise TimeoutError
            return json.dumps(self._frames.pop(0), ensure_ascii=False)

        def send(self, payload: str | bytes) -> None:
            del payload

    fake_ws = FakeWebSocket()
    uuid_values = iter([FakeUuid("chat-req"), FakeUuid("connect-req")])

    monkeypatch.setattr(clients_module, "ws_connect", lambda *args, **kwargs: fake_ws)
    monkeypatch.setattr(clients_module, "uuid4", lambda: next(uuid_values))

    client = OpenClawGatewayClient(
        "ws://127.0.0.1:18789",
        token="gateway-token",
        state_dir=str(tmp_path),
    )

    events = list(
        client.stream_chat(
            session_key="assistant:s1",
            message="你好",
            idempotency_key="idem-1",
            timeout_ms=1000,
        )
    )

    assert [event.kind for event in events] == ["assistant_text", "assistant_text", "final"]
    assert events[0].delta == "你好"
    assert events[1].delta == "，世界"
    assert events[-1].result is not None
    assert events[-1].result.reply_text == "你好，世界"


def test_send_chat_uses_grok2api_http_when_configured(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, payload: dict[str, object]) -> None:
            self._payload = payload
            self.status_code = 200
            self.is_success = True
            self.text = json.dumps(payload, ensure_ascii=False)

        def json(self) -> dict[str, object]:
            return self._payload

    class FakeHttpClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def post(self, path: str, *, headers: dict[str, str], json: dict[str, object], timeout: float):
            self.calls.append(
                {"path": path, "headers": headers, "json": json, "timeout": timeout}
            )
            return FakeResponse(
                {
                    "id": "chatcmpl-http-1",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": '{"reply_text":"好的，已切到 4.20。","actions":[]}',
                            }
                        }
                    ],
                }
            )

    fake_client = FakeHttpClient()
    monkeypatch.setattr(clients_module.httpx, "Client", lambda *args, **kwargs: fake_client)
    monkeypatch.setenv("GROK2API_MODEL", "grok-4.20-beta")

    client = OpenClawGatewayClient("http://127.0.0.1:8000", token="api-key")
    result = client.send_chat(session_key="assistant:s1", message="你好", timeout_ms=1000)

    assert result.run_id == "chatcmpl-http-1"
    assert result.reply_text == "好的，已切到 4.20。"
    assert fake_client.calls[0]["path"] == "/v1/chat/completions"
    assert fake_client.calls[0]["headers"]["Authorization"] == "Bearer api-key"
    assert fake_client.calls[0]["json"]["model"] == "grok-4.20-beta"
    assert fake_client.calls[0]["json"]["messages"][0]["role"] == "system"
    assert "reasoning_effort" not in fake_client.calls[0]["json"]
    assert fake_client.calls[0]["json"]["tools"][0]["function"]["name"] == "query_status"
    assert fake_client.calls[0]["json"]["tool_choice"] == "auto"
    assert fake_client.calls[0]["json"]["stream"] is False


def test_stream_chat_uses_grok2api_sse_when_configured(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, lines: list[str]) -> None:
            self._lines = lines
            self.status_code = 200
            self.is_success = True
            self.text = ""

        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def iter_lines(self):
            yield from self._lines

    class FakeHttpClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def stream(self, method: str, path: str, *, headers: dict[str, str], json: dict[str, object], timeout):
            self.calls.append(
                {
                    "method": method,
                    "path": path,
                    "headers": headers,
                    "json": json,
                    "timeout": timeout,
                }
            )
            return FakeResponse(
                [
                    'data: {"id":"chatcmpl-http-2","choices":[{"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
                    'data: {"id":"chatcmpl-http-2","choices":[{"delta":{"content":"你好"},"finish_reason":null}]}',
                    'data: {"id":"chatcmpl-http-2","choices":[{"delta":{"content":"，4.20"},"finish_reason":null}]}',
                    "data: [DONE]",
                ]
            )

    fake_client = FakeHttpClient()
    monkeypatch.setattr(clients_module.httpx, "Client", lambda *args, **kwargs: fake_client)
    monkeypatch.setenv("GROK2API_MODEL", "grok-4.20-beta")

    client = OpenClawGatewayClient("http://127.0.0.1:8000", token="api-key")
    events = list(client.stream_chat(session_key="assistant:s1", message="你好", timeout_ms=1000))

    assert [event.kind for event in events] == ["assistant_text", "assistant_text", "final"]
    assert events[0].delta == "你好"
    assert events[1].delta == "，4.20"
    assert events[-1].result is not None
    assert events[-1].result.reply_text == "你好，4.20"
    assert fake_client.calls[0]["path"] == "/v1/chat/completions"
    assert fake_client.calls[0]["json"]["model"] == "grok-4.20-beta"
    assert fake_client.calls[0]["json"]["messages"][0]["role"] == "system"
    assert "reasoning_effort" not in fake_client.calls[0]["json"]
    assert fake_client.calls[0]["json"]["tools"][0]["function"]["name"] == "query_status"
    assert fake_client.calls[0]["json"]["tool_choice"] == "auto"
    assert fake_client.calls[0]["json"]["stream"] is True


def test_stream_chat_tool_call_without_content_does_not_invent_hao_de(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, lines: list[str]) -> None:
            self._lines = lines
            self.status_code = 200
            self.is_success = True
            self.text = ""

        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def iter_lines(self):
            yield from self._lines

    class FakeHttpClient:
        def stream(self, method: str, path: str, *, headers: dict[str, str], json: dict[str, object], timeout):
            del method, path, headers, json, timeout
            return FakeResponse(
                [
                    'data: {"id":"chatcmpl-tool-only","choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"servo_nod","arguments":"{\\"count\\":1}"}}]},"finish_reason":null}]}',
                    "data: [DONE]",
                ]
            )

    monkeypatch.setattr(clients_module.httpx, "Client", lambda *args, **kwargs: FakeHttpClient())

    client = OpenClawGatewayClient("http://127.0.0.1:8000", token="api-key")
    events = list(client.stream_chat(session_key="assistant:s1", message="你喜欢苹果吗", timeout_ms=1000))

    assert [event.kind for event in events] == ["tool_action", "final"]
    assert events[-1].result is not None
    assert events[-1].result.reply_text == ""
    assert [action.name for action in events[-1].result.actions] == ["servo_nod"]
    assert events[-1].result.actions[0].arguments == {"count": 1}


def test_grok2api_reasoning_effort_is_optional_env_override(monkeypatch) -> None:
    monkeypatch.setenv("GROK2API_REASONING_EFFORT", "low")

    client = OpenClawGatewayClient(
        "http://127.0.0.1:8000",
        token="api-key",
        function_tools=[],
    )

    payload = client._build_http_chat_payload(message="你好", stream=False)

    assert payload["reasoning_effort"] == "low"


def test_grok2api_uses_json_output_for_local_action_planner() -> None:
    request = build_openclaw_chat_request("打开绿色的灯")
    client = OpenClawGatewayClient(
        "http://127.0.0.1:8000",
        token="api-key",
        function_tools=[],
    )

    payload = client._build_http_chat_payload(message=request.message, stream=False)

    assert payload["response_format"] == {"type": "json_object"}


def test_grok2api_omits_tools_when_tool_call_followup_disables_tools() -> None:
    client = OpenClawGatewayClient(
        "http://127.0.0.1:8000",
        token="api-key",
        function_tools=[
            {
                "type": "function",
                "function": {
                    "name": "servo_nod",
                    "description": "点头",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )

    payload = client._build_http_chat_payload(
        message="工具已经执行，请给最终回答。",
        stream=False,
        allow_tools=False,
    )

    assert "tools" not in payload
    assert "tool_choice" not in payload


def test_whisper_transcribe_file_normalizes_traditional_chinese(monkeypatch, tmp_path: Path) -> None:
    class FakeResponse:
        def __init__(self) -> None:
            self.headers = {"content-type": "application/json"}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"text": "大開紅色的燈", "language": "zh"}

    class FakeHttpClient:
        def post(self, path: str, *, data: dict[str, str], files: dict[str, object]):
            del path, data, files
            return FakeResponse()

    monkeypatch.setattr(clients_module.httpx, "Client", lambda *args, **kwargs: FakeHttpClient())

    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"RIFFstub")

    client = WhisperHttpClient("http://127.0.0.1:8081")
    result = client.transcribe_file(str(audio_path), language="zh")

    assert result.text == "大开红色的灯"
    assert result.language == "zh"


def test_qwen_asr_transcribe_file_uses_chat_completions_audio_payload(
    monkeypatch,
    tmp_path: Path,
) -> None:
    class FakeResponse:
        headers = {"content-type": "application/json"}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "你好，小派。帮我打开绿色的灯。",
                            "annotations": [{"type": "audio_info", "language": "zh"}],
                        }
                    }
                ]
            }

    class FakeHttpClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def post(self, path: str, *, headers: dict[str, str], json: dict[str, object]):
            self.calls.append({"path": path, "headers": headers, "json": json})
            return FakeResponse()

    fake_client = FakeHttpClient()
    monkeypatch.setattr(clients_module.httpx, "Client", lambda *args, **kwargs: fake_client)

    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"RIFFstub")
    client = QwenAsrClient(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        api_key="test-key",
        prompt="短中文控制指令。",
    )

    result = client.transcribe_file(str(audio_path), language="zh")

    assert result.text == "你好，小派。帮我打开绿色的灯。"
    assert result.language == "zh"
    assert fake_client.calls[0]["path"] == "/chat/completions"
    assert fake_client.calls[0]["headers"]["Authorization"] == "Bearer test-key"
    payload = fake_client.calls[0]["json"]
    assert payload["model"] == "qwen3-asr-flash"
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1]["content"][0]["type"] == "input_audio"
    assert payload["asr_options"]["language"] == "zh"


def test_piper_stream_synthesize_yields_start_audio_and_end(monkeypatch) -> None:
    class FakeWebSocket:
        def __init__(self) -> None:
            self._frames: list[str | bytes] = [
                json.dumps({"type": "start", "sample_rate_hz": 22050}),
                b"\x01\x02",
                b"\x03\x04",
                json.dumps({"type": "end"}),
            ]
            self.sent: list[object] = []

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str | bytes:
            del timeout
            if not self._frames:
                raise TimeoutError
            return self._frames.pop(0)

        def send(self, payload: str | bytes) -> None:
            self.sent.append(json.loads(payload))

    fake_ws = FakeWebSocket()
    monkeypatch.setattr(clients_module, "ws_connect", lambda *args, **kwargs: fake_ws)

    client = PiperHttpClient("http://127.0.0.1:5000")
    events = list(client.stream_synthesize("你好"))

    assert [event.kind for event in events] == ["start", "audio", "audio", "end"]
    assert events[0].sample_rate_hz == 22050
    assert events[1].audio == b"\x01\x02"
    assert fake_ws.sent == [{"text": "你好", "voice": None}]


def test_qwen_tts_stream_synthesize_uses_dashscope_websocket_protocol(monkeypatch) -> None:
    class FakeWebSocket:
        def __init__(self) -> None:
            self._frames: list[str | bytes] = [
                json.dumps({"header": {"event": "task-started"}}),
                b"\x01\x02",
                b"\x03\x04",
                json.dumps({"header": {"event": "task-finished"}}),
            ]
            self.sent: list[dict[str, object]] = []
            self.headers: dict[str, str] = {}

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str | bytes:
            del timeout
            if not self._frames:
                raise TimeoutError
            return self._frames.pop(0)

        def send(self, payload: str | bytes) -> None:
            self.sent.append(json.loads(payload))

    fake_ws = FakeWebSocket()

    def fake_connect(*args, **kwargs):
        del args
        fake_ws.headers = kwargs["additional_headers"]
        return fake_ws

    monkeypatch.setattr(clients_module, "ws_connect", fake_connect)

    client = QwenTtsClient(
        "wss://dashscope-intl.aliyuncs.com/api-ws/v1/inference",
        api_key="test-key",
        model="cosyvoice-v3-flash",
        voice="longanyang",
    )
    events = list(client.stream_synthesize("你好"))

    assert [event.kind for event in events] == ["start", "audio", "audio", "end"]
    assert events[0].sample_rate_hz == 22050
    assert events[1].audio == b"\x01\x02"
    assert fake_ws.headers["Authorization"] == "bearer test-key"
    assert fake_ws.sent[0]["header"]["action"] == "run-task"
    assert fake_ws.sent[0]["payload"]["model"] == "cosyvoice-v3-flash"
    assert fake_ws.sent[0]["payload"]["parameters"]["voice"] == "longanyang"
    assert fake_ws.sent[1]["header"]["action"] == "continue-task"
    assert fake_ws.sent[1]["payload"]["input"]["text"] == "你好"
    assert fake_ws.sent[2]["header"]["action"] == "finish-task"


def test_whisper_stream_session_sends_audio_and_receives_events(monkeypatch) -> None:
    class FakeWebSocket:
        def __init__(self) -> None:
            self._frames = [
                json.dumps({"type": "start", "sample_rate_hz": 16000}),
                json.dumps({"type": "partial", "text": "你好"}),
                json.dumps({"type": "final", "text": "你好世界", "language": "zh"}),
                json.dumps({"type": "end"}),
            ]
            self.sent: list[object] = []
            self.end_requested = False

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str:
            if timeout == 0.0 and self._frames and json.loads(self._frames[0]).get("type") in {"final", "end"}:
                raise TimeoutError
            if not self._frames:
                raise TimeoutError
            return self._frames.pop(0)

        def send(self, payload: str | bytes) -> None:
            if isinstance(payload, bytes):
                self.sent.append(payload)
            else:
                decoded = json.loads(payload)
                if decoded.get("type") == "end":
                    self.end_requested = True
                self.sent.append(decoded)

    fake_ws = FakeWebSocket()
    monkeypatch.setattr(clients_module, "ws_connect", lambda *args, **kwargs: fake_ws)

    client = WhisperHttpClient("http://127.0.0.1:8081")
    with client.stream_transcribe(language="zh", sample_rate_hz=16000) as session:
        session.send_audio(b"\x00\x01")
        initial_events = session.drain_events(timeout_s=0.0)
        final_events = session.finish(timeout_s=1.0)

    assert [event.kind for event in initial_events] == ["start", "partial"]
    assert initial_events[1].text == "你好"
    assert [event.kind for event in final_events] == ["final", "end"]
    assert final_events[0].text == "你好世界"
    assert final_events[0].language == "zh"
    assert fake_ws.sent[0] == {
        "type": "start",
        "language": "zh",
        "sample_rate_hz": 16000,
        "channels": 1,
    }
    assert fake_ws.sent[1] == b"\x00\x01"
    assert fake_ws.sent[2] == {"type": "end"}


def test_dialog_reply_and_action_result_round_trip() -> None:
    dialog = DialogReplyEnvelope(
        session_id="s1",
        reply_text="已打开灯",
        created_at_ms=1,
        session_started_at_ms=1,
        latency_ms=50,
        actions=[{"name": "set_led", "arguments": {"on": True}}],
    )
    parsed_dialog = DialogReplyEnvelope.from_json(dialog.to_json())
    assert parsed_dialog.to_dialog_reply().actions[0].name == "set_led"

    action_result = ActionResultEnvelope(
        session_id="s1",
        created_at_ms=2,
        session_started_at_ms=1,
        latency_ms=10,
        receipts=[{"ok": True, "name": "set_led", "latency_ms": 10, "message": "ok"}],
        source="focus_guardian_node",
    )
    parsed_result = ActionResultEnvelope.from_json(action_result.to_json())
    assert parsed_result.parsed_receipts()[0].name == "set_led"
    assert parsed_result.source == "focus_guardian_node"


def test_focus_event_envelope_round_trips_finished_stats() -> None:
    event = FocusEventEnvelope(
        focus_session_id="focus-1",
        event_type="finished",
        severity="info",
        message="done",
        created_at_ms=3000,
        score=86,
        started_at_ms=1000,
        ended_at_ms=3000,
        target_minutes=45,
        effective_seconds=2400,
        away_count=1,
        unstable_count=0,
        phone_missing_count=1,
    )

    parsed = FocusEventEnvelope.from_json(event.to_json())

    assert parsed == event


def test_endpoint_config_reads_token_file(tmp_path: Path, monkeypatch) -> None:
    token_file = tmp_path / "gateway.token"
    token_file.write_text("secret-token\n", encoding="utf-8")
    monkeypatch.delenv("OPENCLAW_TOKEN", raising=False)
    monkeypatch.setenv("OPENCLAW_TOKEN_FILE", str(token_file))

    config = EndpointConfig.from_env()
    assert config.openclaw_token == "secret-token"


def test_endpoint_config_reads_openclaw_latency_tuning(monkeypatch) -> None:
    monkeypatch.setenv("OPENCLAW_CHAT_TIMEOUT_MS", "16000")
    monkeypatch.setenv("OPENCLAW_IDLE_AFTER_CONTENT_MS", "450")

    config = EndpointConfig.from_env()

    assert config.openclaw_chat_timeout_ms == 16000
    assert config.openclaw_idle_after_content_ms == 450


def test_endpoint_config_defaults_wake_ack_prompt(monkeypatch) -> None:
    monkeypatch.delenv("ASSISTANT_WAKE_ACK_ENABLED", raising=False)
    monkeypatch.delenv("ASSISTANT_WAKE_ACK_TEXT", raising=False)

    config = EndpointConfig.from_env()

    assert config.wake_word_ack_enabled is True
    assert config.wake_word_ack_text == "我在，请讲"


def test_endpoint_config_enables_streaming_tts_by_default(monkeypatch) -> None:
    monkeypatch.delenv("ASSISTANT_STREAMING_TTS_ENABLED", raising=False)

    config = EndpointConfig.from_env()

    assert config.streaming_tts_enabled is True


def test_endpoint_config_can_disable_streaming_tts(monkeypatch) -> None:
    monkeypatch.setenv("ASSISTANT_STREAMING_TTS_ENABLED", "false")

    config = EndpointConfig.from_env()

    assert config.streaming_tts_enabled is False


def test_endpoint_config_reads_camera_rotation(monkeypatch) -> None:
    monkeypatch.setenv("ASSISTANT_CAMERA_ROTATE", "180")

    config = EndpointConfig.from_env()

    assert config.camera_rotate_degrees == 180


def test_endpoint_config_ignores_invalid_camera_rotation(monkeypatch) -> None:
    monkeypatch.setenv("ASSISTANT_CAMERA_ROTATE", "45")

    config = EndpointConfig.from_env()

    assert config.camera_rotate_degrees == 0


def test_endpoint_config_defaults_to_qwen_tts_with_asr_key_fallback(monkeypatch) -> None:
    monkeypatch.delenv("ASSISTANT_TTS_PROVIDER", raising=False)
    monkeypatch.delenv("QWEN_TTS_API_KEY", raising=False)
    monkeypatch.setenv("QWEN_ASR_API_KEY", "asr-key")

    config = EndpointConfig.from_env()

    assert config.tts_provider == "qwen"
    assert config.qwen_tts_api_key == "asr-key"
    assert config.qwen_tts_model == "cosyvoice-v3-flash"
    assert config.qwen_tts_voice == "longanhuan"
