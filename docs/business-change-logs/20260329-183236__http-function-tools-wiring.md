# Business Change Record

- Timestamp: 2026-03-29 18:32:36 +0800
- Feature/Module: http-function-tools-wiring
- Summary: 将 Capability Registry 导出的 function tools 真正接入 OpenAI-compatible HTTP 请求链路。

## Change Direction
- From: `Capability Registry` 和 `ToolHub` 已能导出 `function tools`，但 `openai_http` 请求并未携带 `tools/tool_choice`，HTTP provider 实际还没接入统一能力模型。
- To: HTTP provider 现在会自动携带 registry 导出的 `function tools` 和 `tool_choice=auto`，模型的 function calling 已与统一 capability 定义打通。

## Key Changes
- 在 `CapabilityRegistry` 中新增 `list_function_tools()`，由单一事实来源统一导出 function tools。
- `ToolHub.list_function_tools()` 改为直接委托 registry，避免工具描述再次分叉。
- `OpenClawGatewayClient` 在 HTTP 模式下默认加载 function tools，并在请求体中写入 `tools` 与 `tool_choice`。
- `protocols/factory.py` 构建 HTTP connector 时显式传入 function tools，保证运行时路径与默认 client 行为一致。
- 为 registry 导出和 HTTP payload 增加测试断言。

## Impacted Files
- `docs/business-change-logs/20260329-183236__http-function-tools-wiring.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/factory.py`
- `tests/test_architecture_layers.py`
- `tests/test_clients_and_envelopes.py`
