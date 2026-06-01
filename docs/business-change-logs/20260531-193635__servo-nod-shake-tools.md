# Business Change Record

- Timestamp: 2026-05-31 19:36:35 +0800
- Feature/Module: servo-nod-shake-tools

## Change Direction
- From: 舵机只暴露servo_wave一个泛化工具，动作混合左右摆动和轻微上下点头，LLM难以明确表达点头/摇头。
- To: 舵机新增servo_shake左右摇头和servo_nod上下点头两个语义化工具，旧servo_wave保留为组合摆动。

## Key Changes
- 在能力注册表、MCP/function tools、板级绑定和ToolHub分发中加入servo_shake与servo_nod。
- TrackingServoAdapter与vision_tracking_node分别支持shake和nod命令。
- 本地意图将点头/上下映射到servo_nod，将摇头/左右映射到servo_shake，并补充回归测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/boards/rpi4_voice_hat.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/servo_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `tests/test_focus_feature.py`
- `tests/test_architecture_layers.py`
- `tests/test_mcp_server.py`
