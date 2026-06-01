# Business Change Record

- Timestamp: 2026-05-30 18:06:38 +0800
- Feature/Module: focus-vision-hardware-runtime

## Change Direction
- From: 视觉专注跟踪运行环境缺少容器内摄像头/OpenCV/pigpio 支持，舵机对象初始化可能在节点启动时立即输出角度。
- To: ROS2 容器可访问 USB 摄像头并导入 OpenCV，默认通过宿主机 pigpiod 控制 GPIO12/GPIO23 舵机，视觉节点只在开始跟踪后输出舵机角度。

## Key Changes
- ros2_app 镜像安装 python3-opencv 和 pigpio Python 包。
- compose 将 /dev/video0 映射到 ros2_app 容器。
- 专注跟踪默认启用 ASSISTANT_TRACKING_USE_PIGPIO=true。
- PanTiltServoRig 创建 AngularServo 时使用 initial_angle=None，避免节点启动即归中。

## Impacted Files
- `.env.example`
- `compose.yaml`
- `docker/ros2_app/Dockerfile`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
