# Business Change Record

- Timestamp: 2026-06-05 09:50:19 +0800
- Feature/Module: focus-face-vision-tracking-optimization
- Summary: 优化树莓派视觉跟踪的人脸默认目标、配置传递和检测稳定性。

## Change Direction
- From: 摄像头看着用户时多数自然语言入口默认跟踪 person，检测阈值和目标面积偏向整个人形，检测结果逐帧直接驱动云台，短暂漏检会立即影响稳定性。
- To: 摄像头看着用户时默认跟踪 face，使用更适合近距离人脸的检测阈值和面积门槛，并在云台控制前对人脸检测框进行短窗口平滑与短暂丢帧保持。

## Key Changes
- 将本地意图、Tool Hub、适配器、能力描述和 LLM 工具提示中的 start_tracking 默认目标统一为 face。
- 将默认人脸检测阈值从 0.6 调整为 0.5，默认最小目标面积从 0.015 调整为 0.008，并在 .env.example 与 compose.yaml 中暴露这些配置。
- 新增 SmoothedDetectionTracker，对最近检测框做加权平均，并在最多 3 帧短暂漏检时保持最近目标，减少云台抖动和误判丢失。
- 补充本地意图默认人脸跟踪与检测平滑单元测试。

## Impacted Files
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/servo_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tracking.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `tests/test_focus_feature.py`
