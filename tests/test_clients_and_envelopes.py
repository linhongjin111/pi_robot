import json
from pathlib import Path

import pi_voice_terminal.core.clients as clients_module
from pi_voice_terminal.core.clients import (
    OpenClawGatewayClient,
    build_openclaw_chat_request,
    extract_actions_from_tool_events,
    extract_text_from_agent_stream_payload,
    extract_text_from_openclaw_message,
    extract_text_from_response_payload,
    extract_structured_reply_from_text,
    sanitize_spoken_reply_text,
)
from pi_voice_terminal.core.config import EndpointConfig
from pi_voice_terminal.core.envelopes import ActionResultEnvelope, DialogReplyEnvelope


def test_extract_text_from_openclaw_message() -> None:
    message = {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "第一句"},
            {"type": "output_text", "text": "第二句"},
        ],
    }

    assert extract_text_from_openclaw_message(message) == "第一句\n\n第二句"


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
            self.sent: list[dict[str, object]] = []

        def __enter__(self) -> "FakeWebSocket":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def recv(self, timeout: float | None = None) -> str:
            del timeout
            if not self._frames:
                raise TimeoutError
            return json.dumps(self._frames.pop(0), ensure_ascii=False)

        def send(self, payload: str) -> None:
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
    )
    parsed_result = ActionResultEnvelope.from_json(action_result.to_json())
    assert parsed_result.parsed_receipts()[0].name == "set_led"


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
