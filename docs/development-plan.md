# Development Plan

## MVP Acceptance

做到下面这些，即可视为第一阶段完成：

- 能按键录音
- 本地完成一次 ASR
- 本地 `OpenClaw Gateway` 收到文本并转发到远端 LLM
- 返回结构化回复和动作
- 本地执行一个白名单动作
- 本地播报回复
- 输出完整时延日志

## Implementation Order

1. 搭建 `docker compose`
2. 跑通 `OpenClaw Gateway`
3. 跑通 `whisper-server`
4. 跑通 `Piper`
5. 实现 `audio_io_node`
6. 实现 `session_manager_node`
7. 实现 `asr_bridge_node`
8. 实现 `openclaw_bridge_node`
9. 实现 `tts_bridge_node`
10. 实现 `action_executor_node`
11. 实现 `metrics_node`
12. 最后接入 `wake_vad_node`

## First Milestones

### M1: Repo And Compose Skeleton

- 明确目录结构
- 补齐环境变量样例
- 创建容器与卷挂载草图

### M2: ROS2 Control Plane Skeleton

- 建立 ROS2 工作区
- 固定 topics/services/actions 命名
- 实现最小状态机核心

### M3: Local Bridge Layer

- `asr_bridge_node` 对接本地 Whisper HTTP
- `openclaw_bridge_node` 定义 Gateway 客户端接口
- `tts_bridge_node` 定义 Piper 客户端接口

### M4: Skill Execution And Observability

- 白名单技能注册表
- 参数校验
- 超时熔断
- 结构化日志与指标采集

## Risks

- 树莓派本机尚未安装 Docker/ROS2 时，本仓库只能先完成骨架与代码开发，无法直接在此机器上验收容器联调
- `OpenClaw Gateway` 实际消息格式需以官方文档和运行时返回为准，桥接层必须保留协议适配余地
- `whisper.cpp` 与 `Piper` 的模型体积会影响 Pi 4 的首次部署体验，需要明确模型下载脚本和磁盘占用策略
- 如果宿主机已经启用了 `openclaw gateway`，默认 `docker compose up` 不应再拉起容器化网关，否则会与 `18789` 端口冲突
