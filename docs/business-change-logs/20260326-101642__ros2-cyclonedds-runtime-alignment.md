# Business Change Record

- Timestamp: 2026-03-26 10:16:42 +0800
- Feature/Module: ros2 cyclonedds runtime alignment

## Change Direction
- From: `ros2_app` 镜像缺少 `rmw_cyclonedds_cpp` 运行时库，容器必须手工覆盖成 `rmw_fastrtps_cpp` 才能启动。
- To: `ros2_app` 镜像内置 `CycloneDDS` 运行时依赖，按项目默认 `.env` 直接以 `rmw_cyclonedds_cpp` 启动。

## Key Changes
- 在 `ros2_app` Docker 镜像中补装 `ros-jazzy-rmw-cyclonedds-cpp`。
- 重新构建镜像并用默认环境重新创建容器，移除临时运行时绕过。
- 补充学习文档，说明为什么 ROS2 的 RMW 选择必须同时对齐配置和镜像依赖。

## Impacted Files
- `docker/ros2_app/Dockerfile`
- `docs/learning-cyclonedds-container-runtime.md`
