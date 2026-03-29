# Business Change Record

- Timestamp: 2026-03-29 17:31:30 +0800
- Feature/Module: tool-hub-capability-policy
- Summary: Enforce capability metadata and centralize argument validation.

## Change Direction
- From: Capability Registry 中的 timeout、permission、board constraints 和 schema 主要停留在静态定义；技能参数校验分散在 SkillAction、MCP 映射和调用端手写逻辑中。
- To: Tool Hub 现在会执行 Capability Registry 中的 schema、permission、board constraints、timeout 和 audit 策略；技能和 MCP 参数都通过统一的能力定义做归一化和校验。

## Key Changes
- CapabilityDefinition 新增统一参数归一化和 JSON Schema 风格校验。
- ToolHub 新增权限校验、板型约束校验、超时控制、幂等 key 支持和 JSONL 审计日志。
- SkillAction.validate 改为通过 Capability Registry 统一验证，并支持 normalized()。
- MCP 和 OpenClaw 动作提取改为复用统一能力验证逻辑。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/contracts.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/mcp.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/skills.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tool_hub_node.py`
- `tests/test_architecture_layers.py`
- `tests/test_contracts_and_state_machine.py`
- `tests/test_mcp_server.py`
