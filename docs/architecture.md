# Overall Architecture

## Design Goals

- 目标设备：`Raspberry Pi 4 + Raspberry Pi OS 64-bit`
- 目标形态：稳定的端侧语音交互终端
- 部署方式：`Docker Compose + ROS2`
- 云端依赖：仅保留 `LLM provider`
- 安全约束：硬件控制必须走本地白名单执行器，禁止 LLM 直连 GPIO 或 shell

## Runtime Topology

```text
Mic
 -> audio_io_node
 -> wake_vad_node
 -> session_manager_node
 -> asr_bridge_node
 -> whisper.cpp(local)
 -> openclaw_bridge_node
 -> OpenClaw Gateway(local)
 -> remote LLM provider
 -> OpenClaw Gateway(local)
 -> action_executor_node
 -> tts_bridge_node
 -> Piper(local)
 -> playback
 -> Speaker
```

## Container Layout

第一版逻辑上保持 4 个运行单元，避免在 Pi 4 上拆得过碎：

```text
docker compose
├─ ros2_app
├─ whisper_local
├─ openclaw_gateway
└─ piper_local
```

当前这台树莓派已经安装并启用了宿主机 `openclaw gateway` 服务，因此默认运行建议是：

- 直接复用宿主机 `127.0.0.1:18789`
- `compose.yaml` 中的 `openclaw_gateway` 仅保留为可选 profile
- 需要容器化网关时，再使用 `docker compose --profile openclaw-container up -d openclaw_gateway`

这样可以避免宿主机服务和容器同时抢占 `18789`

约束：

- `network_mode: host`
- `restart: unless-stopped`
- 挂载 `/dev/snd`
- 持久化目录：
  - `./state/openclaw`
  - `./models/whisper`
  - `./models/piper`
  - `./logs`
- ROS2 运行参数：
  - `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`
  - `ROS_DOMAIN_ID=20`

## ROS2 Node Responsibilities

- `audio_io_node`
  - 录音、播放、打断、音频缓存
- `wake_vad_node`
  - 语音活动检测，后续可扩展唤醒词
- `session_manager_node`
  - 单会话状态机和超时控制
- `asr_bridge_node`
  - 调用本地 `whisper.cpp` 服务
- `openclaw_bridge_node`
  - 负责与本地 `OpenClaw Gateway` 建立统一桥接
- `tts_bridge_node`
  - 调用本地 `Piper` 服务
- `action_executor_node`
  - GPIO/LED/舵机等白名单技能
- `metrics_node`
  - 时延、CPU、内存、错误统计

## State Machine

```text
IDLE
-> LISTENING
-> ENDPOINTING
-> ASR_RUNNING
-> THINKING
-> EXECUTING
-> SPEAKING
-> IDLE
```

异常分支：

- `SPEAKING -> INTERRUPTED -> LISTENING`
- `ASR_RUNNING -> TIMEOUT -> IDLE`
- `THINKING -> TIMEOUT -> FALLBACK_REPLY -> SPEAKING`
- `EXECUTING -> FAILED -> SPEAKING(error text) -> IDLE`

关键规则：

- 同一时间只允许一个 active session
- `SPEAKING` 状态允许被打断
- LLM 超时不得阻塞主循环
- 任何失败必须回到可恢复状态

## Initial ROS Interfaces

Topics：

- `/assistant/audio_segment`
- `/assistant/asr_text`
- `/assistant/dialog_reply`
- `/assistant/tts_text`
- `/assistant/state`
- `/assistant/playback_state`

Services：

- `/assistant/interrupt_playback`
- `/assistant/execute_skill`
- `/assistant/query_status`

Action：

- `/assistant/device_action`

原则：

- 执行时长超过 `1s` 的能力优先建 `Action`
- 快速控制走 `Service`
- 第一阶段优先保证接口稳定，再考虑自定义 message/interface 包

## Audio Defaults

- 采样率：`16kHz`
- 通道：`mono`
- 格式：`16-bit PCM`
- VAD 帧长：`32ms` 到 `64ms`
- Whisper 输入：短音频段 WAV

## Local Tool Contract

OpenClaw 到本地执行器之间统一使用结构化动作：

```json
{
  "reply_text": "好的，已帮你打开灯。",
  "actions": [
    {
      "name": "set_led",
      "arguments": {
        "on": true,
        "color": "red"
      }
    }
  ],
  "session_id": "abc123"
}
```

本地技能回执：

```json
{
  "ok": true,
  "name": "set_led",
  "latency_ms": 42,
  "message": "led on"
}
```

对于当前实现，`openclaw_bridge_node` 会同时兼容两种网关返回形态：

- OpenClaw assistant 流式文本直接给出 `reply_text`
- assistant 文本中包含 JSON 合约时，桥接层解析出 `reply_text + actions`

## Fault Tolerance

- `whisper` 超时：回复“没听清，请再说一遍”
- `LLM` 超时：固定兜底回复
- `Piper` 失败：蜂鸣或文本 fallback
- `OpenClaw` 失败：退化为本地规则技能
- 网络断开：保留 2 到 3 个规则型离线命令

## Metrics Baseline

至少采集：

- 录音时长
- VAD 截断耗时
- ASR 耗时
- OpenClaw 往返耗时
- LLM 往返耗时
- TTS 首包耗时
- 端到端总耗时
- CPU / RSS 峰值

建议日志字段：

- `session_id`
- `state_from`
- `state_to`
- `latency_ms`
- `error_code`

## Performance Targets

- 控制类指令端到端：`2s - 4s`
- 简单问答端到端：`3s - 6s`
- 连续 `100 - 200` 轮不崩
- `1 - 2` 小时 soak test 无明显泄漏
- 播报支持中断与恢复
