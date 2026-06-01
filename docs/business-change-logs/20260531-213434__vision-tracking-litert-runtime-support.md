# Business Change Record

- Timestamp: 2026-05-31 21:34:34 +0800
- Feature/Module: vision-tracking-litert-runtime-support

## Change Direction
- From: 视觉跟踪只尝试 tflite_runtime 或 tensorflow 加载 TFLite 模型；在当前 Python 3.12/aarch64 容器里这两个解释器缺失时只能退回 Haar 人脸检测。
- To: 视觉跟踪额外支持 ai-edge-litert 的 Interpreter 导入路径；安装 LiteRT runtime 后可直接加载项目内 /models/tracking/detect.tflite，未安装时仍安全退回人脸检测。

## Key Changes
- PersonFaceDetector._load_tflite 增加 ai_edge_litert.interpreter 兼容导入。
- 保留缺失解释器时的人脸 fallback，避免摄像头跟踪功能完全不可用。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
