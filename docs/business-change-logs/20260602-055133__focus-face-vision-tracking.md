# Business Change Record

- Timestamp: 2026-06-02 05:51:33 +0800
- Feature/Module: focus-face-vision-tracking

## Change Direction
- From: 专注模式启动和恢复视觉跟踪时固定使用 COCO person 目标；人脸只在手动人脸跟踪或 TFLite 未命中后作为 Haar fallback 使用。
- To: 专注模式默认使用 face 目标；视觉节点在 face 目标下优先加载 OpenCV YuNet 人脸模型，模型不可用时回退到 Haar 人脸检测，并保留 person 目标路径。

## Key Changes
- 新增 ASSISTANT_FOCUS_TRACKING_TARGET_LABEL，专注启动/恢复按配置发布 tracking target。
- 新增 ASSISTANT_TRACKING_FACE_MODEL_PATH 和 YuNet FaceDetectorYN 检测路径，face 目标优先用人脸模型。
- 将本地 .env 默认专注目标改为 face，调低人脸面积阈值并放宽丢失帧容忍。
- 补充单元测试覆盖专注目标配置和 YuNet 输出解析。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_guardian_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `tests/test_focus_feature.py`
- `.env`
