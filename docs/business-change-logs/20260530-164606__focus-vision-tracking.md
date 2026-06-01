# Business Change Record

- Timestamp: 2026-05-30 16:46:06 +0800
- Feature/Module: focus-vision-tracking

## Change Direction
- From: 专注监督默认依赖 HC-SR04 距离传感器与手机 ROI 观察，默认拓扑会启动 focus_sensor_node。
- To: 专注监督默认通过 USB 摄像头与 Pan/Tilt 舵机云台发布 tracking_state，由 focus_guardian_node 根据目标稳定、丢失和大幅移动判断专注状态。

## Key Changes
- 新增 vision_tracking_node，订阅 /assistant/tracking_command 并发布 /assistant/tracking_state。
- focus_guardian_node 在 start/resume/pause/stop 专注时发送 tracking_command，并用 tracking_state 驱动 focusing、away、unstable、recovered 状态。
- 默认拓扑改为 vision_tracking_node + focus_guardian_node，不再默认启动 focus_sensor_node，避免 HC-SR04 路径。
- 新增纯逻辑测试覆盖无硬件 tracking_state 状态机与舵机中心偏差控制。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tracking.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_guardian_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/focus.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/runtime_topology.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `.env.example`
- `tests/test_focus_feature.py`
- `tests/test_runtime_topology.py`
