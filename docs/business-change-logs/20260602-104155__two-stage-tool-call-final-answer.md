# Business Change Record

- Timestamp: 2026-06-02 10:41:55 +0800
- Feature/Module: two-stage-tool-call-final-answer

## Change Direction
- From: 模型只返回工具调用且没有文本时，本地可能拒绝执行或用固定话术兜底，动作和最终回答没有标准 agent 二阶段闭环。
- To: 模型只返回工具调用时，本地先执行工具，再用工具回执发起禁用工具的二次 LLM 请求生成最终中文回答。

## Key Changes
- DialogRequestEnvelope 和 OpenClawChatRequest 增加 allow_tools 开关，二次最终回答请求显式关闭工具。
- SessionOrchestratorNode 记录原始 dialog request，在工具回执后发布包含工具结果的 follow-up dialog request。
- HTTP payload 在 allow_tools=False 时不携带 tools/tool_choice，非 HTTP connector 兼容 allow_tools 参数。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/llm_router.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/base.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openai_http.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openclaw_ws.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/mcp_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/mqtt_connector.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/serial_rpc_connector.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_session_orchestrator_node.py`
