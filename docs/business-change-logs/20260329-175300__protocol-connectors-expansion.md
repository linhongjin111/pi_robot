# Business Change Record

- Timestamp: 2026-03-29 17:53:00 +0800
- Feature/Module: protocol-connectors-expansion
- Summary: 将协议层扩展为成体系的多 connector 架构，并把 HTTP provider 接入默认 LLM Router 装配。

## Change Direction
- From: 协议层只有 `openclaw_ws` 一个 connector，`llm_router_node` 也只会装配这一条链路；文档中要求的 OpenAI-compatible HTTP、MCP、MQTT、Serial RPC 还没有统一落地。
- To: 协议层现在具备统一的 connector 工厂、公共错误语义和结果归一化能力，并新增 `openai_http`、`mcp`、`mqtt`、`serial_rpc` 四类 connector；默认运行时会按配置装配 HTTP 和 WS provider。

## Key Changes
- 在 `protocols/base.py` 中集中补充 connector 错误归一化、文本/动作抽取和标准结果封装。
- 新增 `OpenAIHttpConnector`，把 OpenAI-compatible HTTP provider 从 OpenClaw WS 语义中拆出来，作为独立 connector 使用。
- 新增 `McpConnector`、`MqttConnector`、`SerialRpcConnector` 及其 callback/in-process transport，统一走标准 connector 错误码和回复结构。
- 新增 `protocols/factory.py`，由配置驱动构建默认 connector 集合，`llm_router_node` 改为通过工厂装配 provider。
- 配置层增加显式的 HTTP/WS endpoint 字段和默认 provider 顺序，并补全协议层单元测试。

## Impacted Files
- `docs/business-change-logs/20260329-175300__protocol-connectors-expansion.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/__init__.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/base.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/factory.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/mcp_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/mqtt_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openai_http.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openclaw_ws.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/serial_rpc_connector.py`
- `tests/test_protocol_connectors.py`
