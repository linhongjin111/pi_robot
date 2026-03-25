# Pi Voice Terminal

`Pi Voice Terminal` 是一个面向 `Raspberry Pi 4 + Raspberry Pi OS 64-bit` 的端侧语音交互终端。

第一阶段目标不是做聊天 Demo，而是做一条稳定、可监控、可恢复的本地语音交互链路：

- 本地运行 `ROS2`、音频采集/播放、VAD、`whisper.cpp`、`OpenClaw Gateway`、技能执行、`Piper`
- 远端只保留 `LLM provider`
- 使用 `Docker Compose + ROS2 from day 1`
- 通过本地白名单执行器完成 GPIO/舵机等硬件动作

## Architecture

```text
Mic
 -> audio_io_node
 -> wake_vad_node
 -> session_manager_node
 -> asr_bridge_node
 -> whisper.cpp (local)
 -> openclaw_bridge_node
 -> OpenClaw Gateway (local)
 -> remote LLM provider
 -> OpenClaw Gateway (local)
 -> action_executor_node
 -> tts_bridge_node
 -> Piper (local)
 -> playback
 -> Speaker
```

系统职责划分：

- `ROS2`：本地控制面、状态机、音频流程、技能执行、容错、监控
- `OpenClaw Gateway`：本地对话编排和技能决策
- `LLM provider`：远端推理
- `whisper.cpp`：本地 ASR
- `Piper`：本地 TTS

## Planned Repository Layout

```text
.
├─ compose.yaml
├─ docs/
├─ docker/
├─ models/
├─ ros2_ws/
│  └─ src/
├─ skills/
├─ state/
└─ logs/
```

## Current Status

- [x] 仓库初始化
- [x] `uv` 虚拟环境创建
- [x] 架构与实施计划落档
- [x] Compose 骨架
- [x] ROS2 节点骨架
- [x] 本地状态机核心与动作契约
- [ ] ASR / OpenClaw / Piper 真实桥接实现

## Development

1. 创建运行环境：

   ```bash
   cp .env.example .env
   PATH=$HOME/.local/bin:$PATH uv sync --dev
   ```

2. 运行当前可验证内容：

   ```bash
   make check
   ```

3. 在安装好 Docker 的树莓派上启动容器：

   ```bash
   docker compose up --build
   ```

当前仓库已经实现：

- Compose 和容器骨架
- ROS2 Python 包结构
- 单会话状态机核心
- 白名单技能契约和 dry-run 执行器
- 基础节点入口与 launch 文件

## Reference Links

- OpenClaw 安装与平台文档：<https://docs.openclaw.ai/install/index>
- OpenClaw Raspberry Pi：<https://docs.openclaw.ai/install/raspberry-pi>
- OpenClaw Gateway 协议：<https://docs.openclaw.ai/gateway/protocol>
- OpenClaw Skills：<https://docs.openclaw.ai/tools/skills>
- ROS 2 Jazzy on Raspberry Pi：<https://docs.ros.org/en/jazzy/How-To-Guides/Installing-on-Raspberry-Pi.html>
- whisper.cpp：<https://github.com/ggml-org/whisper.cpp>
- Piper：<https://github.com/OHF-Voice/piper1-gpl>
