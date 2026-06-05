import json

import pytest

from pi_voice_terminal.core.contracts import SkillAction, SkillReceipt
from pi_voice_terminal.core.mcp import DeviceMcpServer, MCP_PROTOCOL_VERSION


class FakeExecutor:
    def __init__(self) -> None:
        self.actions: list[SkillAction] = []

    def execute(self, action: SkillAction) -> SkillReceipt:
        self.actions.append(action)
        return SkillReceipt(
            ok=True,
            name=action.name,
            latency_ms=7,
            message=json.dumps(action.arguments, ensure_ascii=False),
        )


def test_initialize_and_list_tools_match_device_shape() -> None:
    server = DeviceMcpServer(FakeExecutor(), server_name="pi", server_version="0.2.0")

    payload = server.initialize()
    tools = server.list_tools()

    assert payload["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert payload["serverInfo"] == {"name": "pi", "version": "0.2.0"}
    assert [tool["name"] for tool in tools] == [
        "self.get_device_status",
        "self.audio_speaker.set_volume",
        "self.light.set_color",
        "self.face.set_expression",
        "self.servo.wave",
        "self.servo.shake",
        "self.servo.nod",
        "self.tracking.start",
        "self.tracking.stop",
        "self.focus.start",
        "self.focus.pause",
        "self.focus.resume",
        "self.focus.stop",
        "self.focus.status",
    ]


def test_tools_call_executes_mapped_local_action() -> None:
    executor = FakeExecutor()
    server = DeviceMcpServer(executor)

    result = server.call_tool("self.audio_speaker.set_volume", {"volume": 35})

    assert result.ok is True
    assert executor.actions == [SkillAction(name="set_volume", arguments={"level": 35})]


def test_tools_call_accepts_legacy_volume_alias_for_compatibility() -> None:
    executor = FakeExecutor()
    server = DeviceMcpServer(executor)

    result = server.call_tool("self.audio_speaker.set_volume", {"volume": 35})

    assert result.ok is True
    assert executor.actions == [SkillAction(name="set_volume", arguments={"level": 35})]


def test_tools_call_executes_face_expression_action() -> None:
    executor = FakeExecutor()
    server = DeviceMcpServer(executor)

    result = server.call_tool(
        "self.face.set_expression",
        {"expression": "happy", "duration_ms": 1500},
    )

    assert result.ok is True
    assert executor.actions == [
        SkillAction(
            name="set_face_expression",
            arguments={"expression": "happy", "duration_ms": 1500},
        )
    ]


def test_execute_skill_action_reuses_tool_mapping_when_available() -> None:
    executor = FakeExecutor()
    server = DeviceMcpServer(executor)

    receipt = server.execute_skill_action(SkillAction(name="set_led", arguments={"on": True}))

    assert receipt.ok is True
    assert executor.actions == [SkillAction(name="set_led", arguments={"on": True})]


def test_handle_jsonrpc_payload_supports_initialize_list_and_call() -> None:
    executor = FakeExecutor()
    server = DeviceMcpServer(executor)

    initialize_response = server.handle_jsonrpc_payload(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    list_response = server.handle_jsonrpc_payload(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    call_response = server.handle_jsonrpc_payload(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "self.light.set_color",
                "arguments": {"on": True, "color": "green"},
            },
        }
    )

    assert initialize_response["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert list_response["result"]["tools"][0]["name"] == "self.get_device_status"
    assert call_response["result"]["isError"] is False
    assert executor.actions[-1] == SkillAction(
        name="set_led",
        arguments={"on": True, "color": "green"},
    )


def test_handle_jsonrpc_payload_returns_errors_for_invalid_requests() -> None:
    server = DeviceMcpServer(FakeExecutor())

    unknown_tool = server.handle_jsonrpc_payload(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "self.unknown", "arguments": {}},
        }
    )
    invalid_arguments = server.handle_jsonrpc_payload(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "self.audio_speaker.set_volume", "arguments": {"volume": 120}},
        }
    )

    assert unknown_tool["error"]["code"] == -32601
    assert invalid_arguments["error"]["code"] == -32601


def test_call_tool_rejects_unknown_tool_name() -> None:
    server = DeviceMcpServer(FakeExecutor())

    with pytest.raises(ValueError, match="Unknown MCP tool"):
        server.call_tool("self.unknown", {})


def test_device_mcp_server_can_expose_assistant_chat_tool() -> None:
    server = DeviceMcpServer(
        FakeExecutor(),
        chat_handler=lambda arguments: {
            "reply_text": f"收到：{arguments['message']}",
            "actions": [{"name": "query_status", "arguments": {}}],
            "provider": "openai_http",
        },
    )

    tools = server.list_tools()
    response = server.handle_jsonrpc_payload(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "assistant.chat",
                "arguments": {"session_key": "assistant:s1", "message": "你好"},
            },
        }
    )

    assert tools[0]["name"] == "assistant.chat"
    assert response["result"]["isError"] is False
    assert response["result"]["structuredContent"]["reply_text"] == "收到：你好"
    assert response["result"]["structuredContent"]["provider"] == "openai_http"
