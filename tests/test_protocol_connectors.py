from __future__ import annotations

import pi_voice_terminal.protocols.factory as factory_module
from pathlib import Path
from types import SimpleNamespace

import pytest

from pi_voice_terminal.core.clients import OpenClawGatewayError
from pi_voice_terminal.protocols.base import ConnectorErrorCode, ProtocolConnectorError
from pi_voice_terminal.protocols.factory import build_chat_connectors
from pi_voice_terminal.protocols.mcp_connector import McpConnector
from pi_voice_terminal.protocols.mqtt_connector import CallbackMqttTransport, MqttConnector
from pi_voice_terminal.protocols.openai_http import OpenAIHttpConnector
from pi_voice_terminal.protocols.serial_rpc_connector import (
    CallbackSerialRpcTransport,
    SerialRpcConnector,
)


def _make_factory_config(tmp_path: Path, **overrides) -> SimpleNamespace:
    values = {
        "openai_http_base_url": "http://127.0.0.1:8000",
        "openclaw_ws_base_url": "ws://127.0.0.1:9000/ws",
        "grok2api_base_url": "http://127.0.0.1:8000",
        "openclaw_token": "secret-token",
        "openclaw_client_state_dir": str(tmp_path / "openclaw-state"),
        "openclaw_idle_after_content_ms": 600,
        "assistant_device_version": "0.2.0",
        "llm_enable_mcp_connector": False,
        "llm_enable_mqtt_connector": False,
        "llm_enable_serial_rpc_connector": False,
        "mqtt_broker_host": "",
        "mqtt_broker_port": 1883,
        "mqtt_username": None,
        "mqtt_password": None,
        "mqtt_request_topic": "assistant/chat/request",
        "mqtt_response_topic": "assistant/chat/response",
        "mqtt_keepalive_seconds": 30,
        "serial_rpc_port": "",
        "serial_rpc_baudrate": 115200,
        "serial_rpc_read_timeout_ms": 1000,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_build_chat_connectors_assembles_http_and_ws_connectors(tmp_path: Path) -> None:
    config = _make_factory_config(tmp_path)

    connectors = build_chat_connectors(config)

    assert [connector.connector_name for connector in connectors] == [
        "openai_http",
        "openclaw_ws",
    ]


def test_build_chat_connectors_can_attach_runtime_protocol_connectors(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(factory_module, "RosMcpTransport", lambda node: object())
    monkeypatch.setattr(
        factory_module,
        "PahoMqttTransport",
        lambda **kwargs: kwargs,
    )
    monkeypatch.setattr(
        factory_module,
        "SerialJsonRpcTransport",
        lambda **kwargs: kwargs,
    )

    config = _make_factory_config(
        tmp_path,
        llm_enable_mcp_connector=True,
        llm_enable_mqtt_connector=True,
        llm_enable_serial_rpc_connector=True,
        mqtt_broker_host="127.0.0.1",
        serial_rpc_port="/dev/ttyUSB0",
    )

    connectors = build_chat_connectors(config, ros_node=object())

    assert [connector.connector_name for connector in connectors] == [
        "openai_http",
        "openclaw_ws",
        "mcp",
        "mqtt",
        "serial_rpc",
    ]


def test_openai_http_connector_normalizes_gateway_auth_errors() -> None:
    class FakeHttpClient:
        def send_chat(self, **kwargs):
            del kwargs
            raise OpenClawGatewayError("bad api key", details={"status_code": 401})

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    connector = OpenAIHttpConnector(FakeHttpClient())

    with pytest.raises(ProtocolConnectorError) as exc_info:
        connector.send_chat(
            session_key="assistant:s1",
            message="你好",
            timeout_ms=1000,
            idle_after_content_ms=600,
        )

    assert exc_info.value.error_code == ConnectorErrorCode.AUTH.value
    assert exc_info.value.retryable is False


def test_mcp_connector_initializes_once_and_parses_structured_reply() -> None:
    class FakeMcpTransport:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def request(self, *, payload, timeout_ms):
            del timeout_ms
            method = payload["method"]
            self.calls.append(method)
            if method == "initialize":
                return {"jsonrpc": "2.0", "id": payload["id"], "result": {"serverInfo": {"name": "fake"}}}
            if method == "tools/list":
                return {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"tools": [{"name": "assistant.chat"}]},
                }
            if method == "tools/call":
                return {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "structuredContent": {
                            "reply_text": "MCP 回复",
                            "actions": [{"name": "query_status", "arguments": {}}],
                        }
                    },
                }
            raise AssertionError(f"unexpected method: {method}")

    transport = FakeMcpTransport()
    connector = McpConnector(transport)

    first = connector.send_chat(
        session_key="assistant:s1",
        message="查询状态",
        timeout_ms=1000,
        idle_after_content_ms=600,
    )
    second = connector.send_chat(
        session_key="assistant:s1",
        message="再次查询状态",
        timeout_ms=1000,
        idle_after_content_ms=600,
    )

    assert first.reply_text == "MCP 回复"
    assert [action.name for action in first.actions] == ["query_status"]
    assert second.reply_text == "MCP 回复"
    assert transport.calls == ["initialize", "tools/list", "tools/call", "tools/call"]


def test_mcp_connector_maps_jsonrpc_errors_to_framework_errors() -> None:
    class FailingMcpTransport:
        def request(self, *, payload, timeout_ms):
            del timeout_ms
            if payload["method"] == "initialize":
                return {"jsonrpc": "2.0", "id": payload["id"], "result": {"serverInfo": {"name": "fake"}}}
            if payload["method"] == "tools/list":
                return {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"tools": [{"name": "assistant.chat"}]},
                }
            return {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "error": {"code": 429, "message": "busy"},
            }

    connector = McpConnector(FailingMcpTransport())

    with pytest.raises(ProtocolConnectorError) as exc_info:
        connector.send_chat(
            session_key="assistant:s1",
            message="你好",
            timeout_ms=1000,
            idle_after_content_ms=600,
        )

    assert exc_info.value.error_code == ConnectorErrorCode.RATE_LIMIT.value
    assert exc_info.value.retryable is True


def test_mqtt_connector_normalizes_callback_transport_payload() -> None:
    def handler(topic: str, payload: dict[str, object], timeout_ms: int) -> dict[str, object]:
        del timeout_ms
        assert topic == "assistant/chat/request"
        return {
            "id": payload["id"],
            "result": {
                "reply_text": "MQTT 回复",
                "actions": [{"name": "set_led", "arguments": {"on": True, "color": "green"}}],
            },
        }

    connector = MqttConnector(
        CallbackMqttTransport(handler),
        request_topic="assistant/chat/request",
    )

    result = connector.send_chat(
        session_key="assistant:s1",
        message="打开绿灯",
        timeout_ms=1000,
        idle_after_content_ms=600,
    )

    assert result.reply_text == "MQTT 回复"
    assert [action.name for action in result.actions] == ["set_led"]
    assert result.actions[0].arguments == {"on": True, "color": "green"}


def test_serial_rpc_connector_performs_handshake_once() -> None:
    calls: list[str] = []

    def handler(method: str, params: dict[str, object], timeout_ms: int) -> dict[str, object]:
        del timeout_ms
        calls.append(method)
        if method == "session.hello":
            assert params["protocol"] == "assistant.serial.rpc.v1"
            return {"ok": True}
        if method == "chat.send":
            return {
                "ok": True,
                "result": {
                    "reply_text": "串口 RPC 回复",
                    "actions": [{"name": "query_status", "arguments": {}}],
                },
            }
        raise AssertionError(f"unexpected method: {method}")

    connector = SerialRpcConnector(CallbackSerialRpcTransport(handler))

    first = connector.send_chat(
        session_key="assistant:s1",
        message="你好",
        timeout_ms=1000,
        idle_after_content_ms=600,
    )
    second = connector.send_chat(
        session_key="assistant:s1",
        message="再说一次",
        timeout_ms=1000,
        idle_after_content_ms=600,
    )

    assert first.reply_text == "串口 RPC 回复"
    assert second.reply_text == "串口 RPC 回复"
    assert calls == ["session.hello", "chat.send", "chat.send"]
