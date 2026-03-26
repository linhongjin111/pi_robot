# 为什么 Docker 里的 ROS2 不能只配环境变量，不装对应的 RMW 库

## 这次解决的是什么问题

项目的 Compose 默认配置一直是：

```env
RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
```

这是合理的，因为当前架构里用了：

- `network_mode: host`
- 多节点 ROS2 通信
- 树莓派本机联调

在这个场景下，`CycloneDDS` 通常比临时乱试更稳定。

但前一版镜像里，只配了环境变量，没有把 `rmw_cyclonedds_cpp` 对应的运行时库装进容器。

结果就是：

- Compose 配置想用 `CycloneDDS`
- 镜像里却没有 `librmw_cyclonedds_cpp.so`

所以容器只能靠临时覆盖：

```env
RMW_IMPLEMENTATION=rmw_fastrtps_cpp
```

才能启动。

这类问题很典型，本质上是“配置宣称支持某个能力，但镜像运行时并不具备这个能力”。

## 这次怎么修的

我没有改 Compose 的默认策略，而是去修镜像本身。

在 `docker/ros2_app/Dockerfile` 里补装了：

```text
ros-jazzy-rmw-cyclonedds-cpp
```

这个包会把 `CycloneDDS` 相关的运行时依赖一并装进镜像。

之后我做了两步验证：

1. 重新构建 `ros2_app` 镜像
2. 删除旧容器，用 `.env` 默认值重新创建

验证结果是：

- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`
- `ros2_app` 直接正常启动
- 不再需要手工改成 `rmw_fastrtps_cpp`

## 为什么这件事不能只靠 Compose 解决

很多人看到 ROS2 启动失败，第一反应是去改：

- `.env`
- `compose.yaml`
- 启动命令

但这里真正的问题不在“你写了什么变量”，而在“镜像里到底有没有这个实现”。

`RMW_IMPLEMENTATION` 只是告诉 ROS2：

> 你应该加载哪一个 RMW 插件

它不会帮你自动下载那个插件。

如果镜像里没有相应的共享库，最后一定会在运行时失败。

所以正确修法应该是：

- 配置保留工程上想要的默认值
- 镜像补齐对应运行时依赖

而不是长期依赖临时环境覆盖。

## 相关基础知识

## 1. ROS2 的 RMW 是什么

RMW 是 ROS Middleware Interface。

你可以把它理解成：

- ROS2 上层节点 API 不变
- 底层到底用哪套 DDS 通信实现，由 RMW 决定

常见的实现有：

- `rmw_fastrtps_cpp`
- `rmw_cyclonedds_cpp`

同样的 ROS2 节点代码，切换不同 RMW 后，发现机制、稳定性、网络表现都会有差异。

## 2. 为什么树莓派 + Docker 场景更容易踩这个坑

因为这个场景同时叠了三层：

- ARM 镜像
- Docker 容器
- ROS2 DDS 发现

只要其中一层的依赖没装全，就会出现：

- 节点代码本身没错
- Compose 看起来也没错
- 但容器一启动就报共享库加载失败

这类问题如果只看业务代码，很容易误判。

## 3. 为什么这次坚持保留 CycloneDDS

这不是“随便选一个能跑就行”。

当前项目从一开始就用了：

- `host network`
- 设备侧多节点
- 后面还要接常驻监听和更多本地节点

所以应该让镜像对齐既定通信方案，而不是让工程默认配置长期失真。

## 实测结论

修复后重新创建容器，容器内环境是：

```text
RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
ASSISTANT_WAKE_WORD_ENABLED=true
```

并且：

- `audio_io_node`
- `wake_vad_node`
- `wake_word_node`
- `session_manager_node`
- `asr_bridge_node`
- `openclaw_bridge_node`
- `tts_bridge_node`
- `action_executor_node`
- `metrics_node`

都正常拉起了。

之后我又手工注入了一条 `打开绿色LED`，下游链路依然成立：

- OpenClaw 回动作
- GPIO 执行成功
- Piper 合成成功

说明这次镜像修复没有引入链路回归。

## 面试时怎么讲

你可以这样说：

“我在树莓派 Docker 化部署 ROS2 时，Compose 默认指定了 `rmw_cyclonedds_cpp`，但镜像里实际上没装对应运行时，导致容器只能靠手动切回 `Fast DDS` 才能启动。后来我把问题收敛到镜像层，在 `ros2_app` 镜像里补装 `ros-jazzy-rmw-cyclonedds-cpp`，然后重新构建并按默认配置拉起，确认系统能直接以 CycloneDDS 运行。这样做的价值是让工程默认配置和镜像能力重新一致，避免后续排查网络和节点发现问题时再被临时绕过干扰。” 
