# Business Change Record

- Timestamp: 2026-05-31 16:45:05 +0800
- Feature/Module: servo-wave-tool-hardware-control

## Change Direction
- From: servo_wave 工具只调用 PlaceholderServoAdapter，返回占位文本 servo pending gpio wiring，不会驱动真实 pan/tilt 舵机。
- To: servo_wave 工具发布 tracking wave 指令，由 vision_tracking_node 使用同一个 PanTiltServoRig 执行实际左右摆动和点头动作，避免与专注跟踪抢占 GPIO。

## Key Changes
- 新增 TrackingServoAdapter，将 servo_wave 转换为 TrackingCommandEnvelope(command=wave)。
- ToolHubNode 使用 TrackingServoAdapter 并发布 tracking_command。
- TrackingCommandEnvelope 增加 count 字段，vision_tracking_node 支持 wave 命令。
- 新增测试覆盖工具发布 wave 指令和视觉节点执行舵机角度序列。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/servo_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tool_hub_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `tests/test_focus_feature.py`
