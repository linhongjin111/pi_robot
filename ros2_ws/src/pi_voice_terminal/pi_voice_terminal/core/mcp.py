from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .capability_registry import CapabilityDefinition, CapabilityRegistry, default_capability_registry
from .contracts import DialogReply, SkillAction, SkillReceipt, normalize_led_color
from .skills import LocalActionExecutor
from .tool_hub import ToolHub

JSON_RPC_VERSION = "2.0"
MCP_PROTOCOL_VERSION = "2024-11-05"


def _text_content(text: str) -> list[dict[str, str]]:
    return [{"type": "text", "text": text}]


def _empty_object_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


def _object_schema(
    *,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


@dataclass(frozen=True)
class McpToolCallResult:
    ok: bool
    text: str
    receipt: SkillReceipt | None = None

    def to_result_payload(self) -> dict[str, Any]:
        return {
            "content": _text_content(self.text),
            "isError": not self.ok,
        }


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    legacy_action_name: str | None
    handler: Callable[[dict[str, Any]], McpToolCallResult]

    def to_descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


class DeviceMcpServer:
    """Small device-side MCP registry following the xiaozhi device tool shape."""

    def __init__(
        self,
        executor: LocalActionExecutor | Any | None = None,
        *,
        server_name: str = "pi-voice-terminal",
        server_version: str = "0.1.0",
        tool_hub: ToolHub | None = None,
        registry: CapabilityRegistry | None = None,
    ) -> None:
        self._tool_hub = tool_hub or getattr(executor, "tool_hub", None)
        self._executor = executor
        self._server_name = server_name
        self._server_version = server_version
        self._registry = registry or (
            self._tool_hub.registry if self._tool_hub is not None else default_capability_registry()
        )
        self._tools = self._build_tools()
        self._tool_by_name = {tool.name: tool for tool in self._tools}
        self._tool_by_action_name = {
            tool.legacy_action_name: tool for tool in self._tools if tool.legacy_action_name
        }

    def initialize(self) -> dict[str, Any]:
        return {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {
                "name": self._server_name,
                "version": self._server_version,
            },
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [tool.to_descriptor() for tool in self._tools]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> McpToolCallResult:
        tool = self._tool_by_name.get(name)
        if tool is None:
            raise ValueError(f"Unknown MCP tool: {name}")
        return tool.handler(arguments or {})

    def execute_skill_action(self, action: SkillAction) -> SkillReceipt:
        action.validate()
        return self._execute_with_backend(action)

    def to_dialog_reply(self, session_id: str, reply_text: str, actions: list[SkillAction]) -> DialogReply:
        return DialogReply(
            reply_text=reply_text,
            actions=actions,
            session_id=session_id,
        )

    def handle_jsonrpc_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        request_id = payload.get("id")
        method = payload.get("method")

        if method == "initialize":
            return self._success(request_id, self.initialize())

        if method == "tools/list":
            return self._success(request_id, {"tools": self.list_tools(), "nextCursor": ""})

        if method == "tools/call":
            params = payload.get("params")
            if not isinstance(params, dict):
                return self._error(request_id, -32602, "tools/call requires object params")
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or not name.strip():
                return self._error(request_id, -32602, "tools/call requires params.name")
            if not isinstance(arguments, dict):
                return self._error(request_id, -32602, "tools/call requires object arguments")
            try:
                result = self.call_tool(name.strip(), arguments)
            except ValueError as exc:
                return self._error(request_id, -32601, str(exc))
            except Exception as exc:  # pragma: no cover - hardware/runtime errors are environment-specific.
                return self._error(request_id, -32000, str(exc))
            return self._success(request_id, result.to_result_payload())

        return self._error(request_id, -32601, f"Unsupported MCP method: {method}")

    def _success(self, request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {
            "jsonrpc": JSON_RPC_VERSION,
            "id": request_id,
            "result": result,
        }

    def _error(self, request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": JSON_RPC_VERSION,
            "id": request_id,
            "error": {
                "code": code,
                "message": message,
            },
        }

    def _build_tools(self) -> list[McpTool]:
        tools: list[McpTool] = []
        for capability in self._registry.list_mcp_capabilities():
            tools.append(
                McpTool(
                    name=capability.mcp_name or capability.name,
                    description=capability.description,
                    input_schema=capability.input_schema,
                    legacy_action_name=capability.legacy_action_name,
                    handler=lambda arguments, capability=capability: self._call_capability(
                        capability,
                        arguments,
                    ),
                )
            )
        return tools

    def _call_capability(
        self,
        capability: CapabilityDefinition,
        arguments: dict[str, Any],
    ) -> McpToolCallResult:
        action = self._tool_arguments_to_skill_action(capability, arguments)
        receipt = self._execute_with_backend(action)
        return McpToolCallResult(ok=receipt.ok, text=receipt.message, receipt=receipt)

    def _tool_arguments_to_skill_action(
        self,
        capability: CapabilityDefinition,
        arguments: dict[str, Any],
    ) -> SkillAction:
        if capability.name == "query_status":
            if arguments:
                raise ValueError("self.get_device_status expects an empty arguments object")
            return SkillAction(name="query_status", arguments={})

        if capability.name == "set_volume":
            volume = arguments.get("volume")
            if not isinstance(volume, int) or not 0 <= volume <= 100:
                raise ValueError("self.audio_speaker.set_volume requires integer volume in [0, 100]")
            return SkillAction(name="set_volume", arguments={"level": volume})

        if capability.name == "set_led":
            on = arguments.get("on")
            if not isinstance(on, bool):
                raise ValueError("self.light.set_color requires boolean on")
            color = arguments.get("color")
            normalized_color = normalize_led_color(color) if color is not None else None
            if color is not None and normalized_color is None:
                raise ValueError("self.light.set_color optional color must be red, green, or blue")
            skill_arguments: dict[str, Any] = {"on": on}
            if normalized_color is not None:
                skill_arguments["color"] = normalized_color
            return SkillAction(name="set_led", arguments=skill_arguments)

        if capability.name == "servo_wave":
            count = arguments.get("count", 1)
            if not isinstance(count, int) or not 1 <= count <= 3:
                raise ValueError("self.servo.wave requires integer count in [1, 3]")
            return SkillAction(name="servo_wave", arguments={"count": count})

        raise ValueError(f"Unsupported MCP capability: {capability.name}")

    def _skill_arguments_to_tool_arguments(self, action: SkillAction) -> dict[str, Any]:
        if action.name == "set_volume":
            return {"volume": action.arguments["level"]}
        if action.name == "set_led":
            tool_arguments: dict[str, Any] = {"on": action.arguments["on"]}
            if "color" in action.arguments:
                tool_arguments["color"] = action.arguments["color"]
            return tool_arguments
        if action.name == "servo_wave":
            return {"count": action.arguments.get("count", 1)}
        return {}

    def _execute_with_backend(self, action: SkillAction) -> SkillReceipt:
        if self._tool_hub is not None:
            return self._tool_hub.execute_skill_action(action)
        if self._executor is None:
            raise RuntimeError("No executor configured for DeviceMcpServer")
        return self._executor.execute(action)
