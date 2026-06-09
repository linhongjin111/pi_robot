# Business Change Record

- Timestamp: 2026-06-07 21:19:04 +0800
- Feature/Module: camera-rotation-runtime-config

## Change Direction
- From: 摄像头帧按设备原始方向直接进入视觉跟踪、专注快照和手机 ROI 检测；摄像头倒装时只能靠物理调整或外部播放器滤镜预览。
- To: 运行时可通过 ASSISTANT_CAMERA_ROTATE 配置 0/90/180/270 度旋转，视觉跟踪、专注快照和手机 ROI 检测统一使用转正后的帧。

## Key Changes
- 新增 ASSISTANT_CAMERA_ROTATE 环境变量，默认 0，非法角度回退到 0。
- 新增摄像头帧旋转 helper，并在 UsbCameraSnapshotAdapter 读帧后应用。
- vision_tracking_node 在人脸/目标检测前应用相同旋转，保证舵机追踪和专注判断方向一致。
- compose.yaml 与 .env.example 暴露配置入口，当前本机 .env 已设置为 180。

## Impacted Files
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/camera_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_sensor_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `tests/test_clients_and_envelopes.py`
