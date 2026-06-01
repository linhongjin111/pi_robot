# Business Change Record

- Timestamp: 2026-05-31 21:20:37 +0800
- Feature/Module: watch-me-vision-tracking-tool

## Change Direction
- From: 摄像头跟踪只能由专注模式间接启动，LLM/本地意图没有独立的看着我或停止跟踪工具；容器默认模型路径指向宿主机学科实践目录，运行时可能看不到模型并退回人脸 fallback。
- To: 看着我、跟踪我、别看我、停止跟踪可以映射为 start_tracking/stop_tracking 工具调用；跟踪模型复制到项目 models/tracking 并通过 /models/tracking 路径供容器使用。

## Key Changes
- 新增 start_tracking 和 stop_tracking 能力、MCP 描述和 function tool 暴露。
- TrackingServoAdapter 发布 tracking start/stop 命令到 vision_tracking_node。
- 本地意图和动作规划提示支持看着我/跟踪我/别看我。
- 将 lab07 detect.tflite 和 coco_labels.txt 复制到项目 models/tracking，并更新配置默认路径。

## Impacted Files
- `.env`
- `.env.example`
- `models/tracking/detect.tflite`
- `models/tracking/coco_labels.txt`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/servo_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/boards/rpi4_voice_hat.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/tool_hub.py`
- `tests/test_architecture_layers.py`
- `tests/test_focus_feature.py`
- `tests/test_mcp_server.py`
