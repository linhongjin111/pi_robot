# Business Change Record

- Timestamp: 2026-05-31 21:50:52 +0800
- Feature/Module: ros2-app-litert-dependency-install

## Change Direction
- From: ros2_app 镜像缺少 TFLite/LiteRT Python runtime，vision_tracking_node 只能在模型存在时仍退回 OpenCV 人脸 fallback。
- To: ros2_app 镜像安装 ai-edge-litert 2.1.5，vision_tracking_node 可以直接加载 /models/tracking/detect.tflite。

## Key Changes
- 在 docker/ros2_app/Dockerfile 中通过清华 PyPI 镜像安装 ai-edge-litert==2.1.5。
- 重建并重启 ros2_app，验证 LiteRT 可加载 lab07 detect.tflite。

## Impacted Files
- `docker/ros2_app/Dockerfile`
