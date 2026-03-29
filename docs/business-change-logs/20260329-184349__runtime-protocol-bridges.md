# Business Change Record

- Timestamp: 2026-03-29 18:43:49 +0800
- Feature/Module: runtime-protocol-bridges
- Summary: 让 MCP、MQTT、Serial RPC 从仅有 connector 类，变成可通过配置启用、可在运行时装配、可由节点桥接的协议通道。

## Change Direction
- From: `MCP / MQTT / Serial RPC` 只有 connector 抽象和单测级回调 transport，默认运行时无法直接装配，也没有真实 bridge/transport 可以上线切换。
- To: 运行时现在支持配置启用 `mcp / mqtt / serial_rpc` connector；MCP 通过 ROS-backed transport 接到本机 `ToolHubNode` 的 `assistant.chat`，MQTT 和 Serial RPC 也有对应 bridge node 与真实 transport 实现，可直接纳入运行时拓扑。

## Key Changes
- 新增 `AssistantChatBridgeService`，统一把一轮 chat 请求桥接到上游 HTTP/WS provider，并复用现有 `LLMRouter` 的重试、熔断与 fallback。
- `DeviceMcpServer` 新增可选 `assistant.chat` tool 和 `structuredContent` 返回能力，`ToolHubNode` 现在可通过 MCP 对外提供 chat 入口。
- 新增 `RosMcpTransport`，让 `McpConnector` 可直接通过现有 ROS MCP request/response topic 进入运行时。
- 为 MQTT 和 Serial RPC 补齐真实 transport 与 bridge server，并新增 `mqtt_bridge_node`、`serial_rpc_bridge_node`。
- 配置层新增 protocol connector / bridge 开关与 MQTT、Serial 参数；运行时拓扑与 console entry points 同步更新。

## Impacted Files
- `docs/business-change-logs/20260329-184349__runtime-protocol-bridges.md`
- `pyproject.toml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/bridge_service.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/mcp.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/mqtt_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/serial_rpc_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tool_hub_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/__init__.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/factory.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/mqtt_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/ros_mcp_transport.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/serial_rpc_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/runtime_topology.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_mcp_server.py`
- `tests/test_protocol_connectors.py`
- `tests/test_runtime_topology.py`
