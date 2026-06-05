# Business Change Record

- Timestamp: 2026-06-04 21:29:40 +0800
- Feature/Module: i2c-oled-face-expression-display

## Change Direction
- From: 语音终端只有 RGB LED、舵机等工具能力，没有独立 OLED 表情屏节点，也没有 LLM 可调用的表情工具。
- To: 系统通过独立 expression_display_node 自动驱动 SSD1306 I2C OLED 表情，并通过 set_face_expression 工具允许 LLM 临时显示语义表情。

## Key Changes
- 新增 FaceExpressionRuntime 状态映射和 SSD1306 I2C 128x64 单色表情渲染适配器。
- 新增 /assistant/display_command 命令通道与 expression_display_node，自动订阅状态、播放、唤醒、动作结果事件。
- 在 Capability Registry、Board Profile、Tool Hub、MCP 工具列表中加入 set_face_expression/self.face.set_expression。
- 为 Docker/Compose/.env 增加 I2C OLED 运行配置和 smbus2/i2c-tools 依赖。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/face_expression.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/display_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/expression_display_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tool_hub_node.py`
- `compose.yaml`
- `.env.example`
- `docker/ros2_app/Dockerfile`
- `tests/test_expression_display.py`
