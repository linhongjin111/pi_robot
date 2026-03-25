from pathlib import Path

from pi_voice_terminal.core.clients import (
    extract_actions_from_tool_events,
    extract_text_from_openclaw_message,
    extract_text_from_response_payload,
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
