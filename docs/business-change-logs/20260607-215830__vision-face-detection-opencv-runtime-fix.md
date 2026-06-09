# Business Change Record

- Timestamp: 2026-06-07 21:58:30 +0800
- Feature/Module: vision-face-detection-opencv-runtime-fix

## Change Direction
- From: ros2_app 容器使用 apt python3-opencv 4.6.0；YuNet 人脸模型在该 OpenCV DNN 运行时报错，cv2.data 缺失导致 Haar 兜底也不稳定，专注模式 face 目标无法可靠识别人脸。
- To: ros2_app 镜像固定安装 opencv-contrib-python-headless 4.12.0.88 覆盖 Python cv2；FaceDetectorYN 与 cv2.data 可用，YuNet 能在专注模式中实时输出 face 检测结果。

## Key Changes
- 在 docker/ros2_app/Dockerfile 中安装 opencv-contrib-python-headless==4.12.0.88。
- 重建 ros2_app 镜像并重启 pi-voice-terminal.service，使新版 OpenCV 在自启运行环境中生效。
- 验证保存画面 face_check_retry.jpg 可返回 YuNet face DetectionBox，实时 /assistant/tracking_state 出现 last_detection_label=face、stable_target_frames=55、missed_frames=0。

## Impacted Files
- `docker/ros2_app/Dockerfile`
