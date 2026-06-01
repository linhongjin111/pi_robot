# Pi Voice Terminal 技术说明文档

## 1. 技术目标

本项目的技术目标是在 Raspberry Pi 4 上构建一个稳定、可恢复、可扩展的端侧语音机器人运行时。系统以 ROS2 作为本地控制面，将语音链路、会话状态机、LLM 路由、本地工具执行、TTS 播放、视觉跟踪和专注监督拆成独立节点，通过 ROS2 Topic/Service 进行通信。

技术关键词：

- ROS2 多节点架构；
- Docker Compose 部署；
- 本地音频采集和播放；
- WebRTC VAD/能量 VAD；
- Whisper/Qwen ASR；
- OpenAI-compatible LLM provider；
- Qwen TTS/Piper TTS；
- Capability Registry + Tool Hub；
- GPIO RGB LED；
- USB 摄像头 + TFLite/OpenCV 检测；
- 双轴舵机云台；
- 专注监督状态机。

## 2. 仓库结构

```text
.
├─ README.md
├─ compose.yaml
├─ pyproject.toml
├─ docker/
│  ├─ ros2_app/
│  ├─ whisper_local/
│  └─ piper_local/
├─ docs/
├─ logs/
├─ models/
├─ ros2_ws/
│  └─ src/pi_voice_terminal/
│     ├─ launch/assistant.launch.py
│     ├─ setup.py
│     └─ pi_voice_terminal/
│        ├─ adapters/
│        ├─ boards/
│        ├─ core/
│        ├─ nodes/
│        ├─ protocols/
│        └─ runtime_topology.py
├─ skills/
├─ state/
└─ tests/
```

关键目录说明：

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/`：ROS2 节点入口。
- `core/`：状态机、配置、协议 envelope、音频处理、意图解析、工具注册等纯逻辑。
- `adapters/`：硬件和能力适配层，例如 GPIO、系统音量、专注命令、舵机。
- `boards/`：板级能力绑定，当前主要是 `Rpi4VoiceHatBoardProfile`。
- `protocols/`：OpenAI HTTP、OpenClaw WS、MCP、MQTT、Serial RPC 等协议连接器。
- `tests/`：核心逻辑单元测试。
- `logs/`：运行时音频、TTS、工具审计、专注日志输出目录。
- `models/`：Whisper、Piper、KWS 或视觉模型目录。

## 3. 默认运行拓扑

默认 launch 文件为：

```text
ros2_ws/src/pi_voice_terminal/launch/assistant.launch.py
```

默认启动 `runtime_topology.py` 中定义的节点：

```text
wake_word_node
session_orchestrator_node
audio_frontend_node
llm_router_node
tool_hub_node
vision_tracking_node
focus_guardian_node
mqtt_bridge_node
serial_rpc_bridge_node
tts_bridge_node
metrics_node
```

其中 `mqtt_bridge_node`、`serial_rpc_bridge_node` 会随默认拓扑启动，但具体桥接能力由环境变量控制；未配置 MQTT Broker 或串口时不会形成可用外部通道。

主链路：

```text
Mic
 -> wake_word_node
 -> session_orchestrator_node
 -> audio_frontend_node
 -> llm_router_node / tool_hub_node
 -> tts_bridge_node
 -> Speaker

Vision / Servo
 -> vision_tracking_node
 -> focus_guardian_node
 -> tool_hub_node
 -> LED / TTS / tracking command
```

## 4. 核心节点职责

### 4.1 wake_word_node

文件：

```text
pi_voice_terminal/nodes/wake_word_node.py
```

职责：

- 常驻打开麦克风监听；
- 将 ALSA 原始音频转换为 16kHz 单声道 S16 PCM；
- 做前置降噪和 VAD；
- 通过 `sherpa_onnx`、`template_kws` 或 Whisper fallback 判断唤醒词；
- 命中后向 `/assistant/wake_event` 发布唤醒事件；
- 监听播放状态，避免 TTS 播放时误唤醒；
- 在会话繁忙时暂停唤醒检测，避免抢占同一个 ALSA 采集设备。

输出：

- `/assistant/wake_event`

### 4.2 session_orchestrator_node

文件：

```text
pi_voice_terminal/nodes/session_orchestrator_node.py
```

职责：

- 管理整体会话状态机；
- 处理手动录音服务 `/assistant/capture_audio`；
- 接收唤醒事件后发布采音请求；
- 接收 ASR 文本后决定走本地快路径或 LLM 路由；是否优先走本地快路径由 `ASSISTANT_RUNTIME_MODE` 是否包含 `local_first` 控制；
- 接收 Dialog Reply 后发布 Tool Call 或 TTS Request；
- 接收工具执行结果和播放结束事件，推动会话回到空闲状态。

核心状态来自 `core/state_machine.py`，典型状态包括：

- `IDLE`
- `LISTENING`
- `ENDPOINTING`
- `ASR_RUNNING`
- `THINKING`
- `EXECUTING`
- `SPEAKING`
- `INTERRUPTED`

### 4.3 audio_frontend_node

文件：

```text
pi_voice_terminal/nodes/audio_frontend_node.py
```

职责：

- 接收 `/assistant/capture_request`；
- 必要时先播放唤醒确认语并等待完成；
- 调用 `arecord` 实时采集；
- 做采样率、声道、格式转换；
- 做降噪和 VAD 端点检测；
- 支持 Whisper 流式 ASR；
- 支持 Qwen ASR 文件识别；
- 保存音频到 `logs/audio/raw/` 或 `logs/audio/segments/`；
- 发布音频片段和 ASR 结果。

输出：

- `/assistant/audio_capture`
- `/assistant/audio_segment`
- `/assistant/asr_text`

### 4.4 llm_router_node

文件：

```text
pi_voice_terminal/nodes/llm_router_node.py
```

职责：

- 接收 `/assistant/dialog_request`；
- 使用 `LLMRouter` 和 `protocols.factory` 构建 provider 连接器；
- 支持 OpenAI-compatible HTTP 和 OpenClaw WebSocket；
- 支持重试、熔断、provider order；
- 支持普通结构化回复；
- 支持流式文本，按句切块发布给 TTS。

输出：

- `/assistant/dialog_chunk`
- `/assistant/dialog_reply`

### 4.5 tool_hub_node

文件：

```text
pi_voice_terminal/nodes/tool_hub_node.py
```

职责：

- 接收 `/assistant/tool_call`；
- 调用 `ToolHub` 校验能力、权限、参数和板级支持；
- 执行本地工具；
- 发布 `/assistant/action_result`；
- 提供 `/assistant/query_status` 服务；
- 处理 MCP JSON-RPC 请求；
- 将专注类工具转为 `/assistant/focus_command`；
- 将舵机工具转为 `/assistant/tracking_command`；
- 将工具审计写入 `logs/tool_hub_audit.jsonl`。

### 4.6 tts_bridge_node

文件：

```text
pi_voice_terminal/nodes/tts_bridge_node.py
```

职责：

- 接收 `/assistant/tts_text`；
- 优先使用 Qwen TTS；
- Qwen 不可用时回退到 Piper；
- 支持流式合成和连续播放；
- 使用 `aplay` 播放音频；
- 支持 `/assistant/interrupt_playback` 打断播放；
- 将合成音频写入 `logs/tts/`；
- 发布 `/assistant/playback_state`。

### 4.7 vision_tracking_node

文件：

```text
pi_voice_terminal/nodes/vision_tracking_node.py
```

职责：

- 接收 `/assistant/tracking_command`；
- 打开 USB 摄像头；
- 使用 TFLite 检测 `person`，模型不可用时回退到 OpenCV Haar 人脸检测；
- 计算目标中心点与画面中心的误差；
- 使用 `ServoTracker` 计算 pan/tilt 舵机角度；
- 通过 `gpiozero.AngularServo` 驱动双轴舵机；
- 发布 `/assistant/tracking_state`；
- 支持 `wave` 命令做舵机摆动。

默认硬件参数：

- 摄像头：`ASSISTANT_FOCUS_CAMERA_INDEX=0`
- Pan 舵机：`ASSISTANT_TRACKING_PAN_GPIO_PIN=12`
- Tilt 舵机：`ASSISTANT_TRACKING_TILT_GPIO_PIN=23`

### 4.8 focus_guardian_node

文件：

```text
pi_voice_terminal/nodes/focus_guardian_node.py
```

职责：

- 接收 `/assistant/focus_command`；
- 创建和维护 `FocusSession`；
- 监听 `/assistant/tracking_state`；
- 判断目标丢失、离座、持续大幅移动、恢复正常和完成；
- 控制 LED 颜色；
- 发布 TTS 提醒；
- 发布 `/assistant/focus_state` 和 `/assistant/focus_event`；
- 将完成统计写入 `logs/focus_sessions.jsonl`。

## 5. ROS2 Topic 和 Service

主要 Topic：

```text
/assistant/wake_event
/assistant/capture_request
/assistant/audio_capture
/assistant/audio_segment
/assistant/asr_text
/assistant/dialog_request
/assistant/dialog_chunk
/assistant/dialog_reply
/assistant/tool_call
/assistant/action_result
/assistant/tts_text
/assistant/playback_state
/assistant/state
/assistant/tracking_command
/assistant/tracking_state
/assistant/focus_command
/assistant/focus_state
/assistant/focus_event
/assistant/mcp_request
/assistant/mcp_response
```

主要 Service：

```text
/assistant/capture_audio
/assistant/interrupt_playback
/assistant/query_status
```

消息格式不是自定义 `.msg`，而是通过 `std_msgs/msg/String` 承载 JSON。JSON 结构定义在：

```text
pi_voice_terminal/core/envelopes.py
```

这样做的好处是开发迭代快，不需要频繁生成 ROS2 自定义消息；代价是运行时需要做好 JSON 校验和版本兼容。

## 6. 能力注册与安全模型

能力定义在：

```text
pi_voice_terminal/core/capability_registry.py
```

默认能力：

| 能力 | 作用 | Adapter | 权限 Scope |
| --- | --- | --- | --- |
| `query_status` | 查询设备状态 | `system` | `device.status.read` |
| `set_volume` | 设置音量 | `system` | `device.audio.basic` |
| `set_led` | 控制 RGB LED | `gpio` | `device.actuator.basic` |
| `servo_wave` | 舵机摆动 | `servo` | `device.actuator.extended` |
| `start_focus_session` | 开始专注 | `focus` | `device.focus.basic` |
| `pause_focus_session` | 暂停专注 | `focus` | `device.focus.basic` |
| `resume_focus_session` | 恢复专注 | `focus` | `device.focus.basic` |
| `stop_focus_session` | 停止专注 | `focus` | `device.focus.basic` |
| `query_focus_status` | 查询专注状态 | `focus` | `device.focus.basic` |

Tool Hub 执行流程：

```text
ToolCallEnvelope
-> CapabilityRegistry 查找能力
-> 参数 schema 校验和 normalize
-> 权限 scope 校验
-> BoardProfile 校验板级支持
-> Adapter 执行
-> SkillReceipt
-> ActionResultEnvelope
-> audit log
```

这保证了 LLM 或外部 MCP 请求只能调用白名单能力，不能直接访问 shell、GPIO、摄像头或文件系统。

## 7. 本地意图快路径

本地意图解析在：

```text
pi_voice_terminal/core/local_intent.py
```

它负责把高频、确定性、低风险的中文指令直接转为工具调用。代码已经实现该能力，但在默认 `.env.example` 的 `ASSISTANT_RUNTIME_MODE=unified_device` 下不会优先启用；如果将运行模式改为包含 `local_first`，`session_orchestrator_node` 会优先尝试本地解析。默认远端 LLM 路径仍会通过 OpenAI-compatible function tools 获取同一批能力定义，并由 Tool Hub 统一执行。

当前支持：

- 状态查询；
- 音量调整；
- LED 开关和红/绿/蓝颜色；
- 舵机摆动；
- 开始/暂停/恢复/停止/查询专注；
- 同一句话内多个硬件动作的组合执行。

示例：

```text
“开始 45 分钟专注”
-> start_focus_session(duration_minutes=45, mode=deep_work)

“我要开始番茄钟”
-> start_focus_session(duration_minutes=25, mode=pomodoro)

“打开绿色的灯并把音量调到 60”
-> set_led(on=true,color=green) + set_volume(level=60)
```

## 8. 专注监督实现

核心逻辑：

```text
pi_voice_terminal/core/focus.py
pi_voice_terminal/core/tracking.py
pi_voice_terminal/nodes/focus_guardian_node.py
pi_voice_terminal/nodes/vision_tracking_node.py
```

### 8.1 FocusSession

`FocusSession` 保存一次专注任务的状态：

- `focus_session_id`
- `target_minutes`
- `started_at_ms`
- `state`
- `effective_seconds`
- `away_count`
- `phone_missing_count`
- `unstable_count`
- `last_snapshot_path`
- `message`

有效专注时间只在 `FOCUSING` 状态累计。检测到离座、手机缺失或目标不稳定后，状态进入 `WARNING`，不会继续增加有效专注时长。

完成后生成 `FocusSessionStats`，分数计算规则为：

```text
score = max(0, 100 - away_count * 8 - phone_missing_count * 10 - unstable_count * 6)
```

### 8.2 视觉专注判断

`vision_tracking_node` 每帧发布 `TrackingStateEnvelope`，包含：

- 是否启用；
- 是否正在 tracking；
- pan/tilt 当前角度；
- 连续稳定帧数；
- 连续丢失帧数；
- 最后检测到的标签；
- 舵机是否 attach；
- 错误信息。

`FocusTrackingMonitor` 根据以下规则判断：

- 连续丢失达到 `lost_grace_frames`：认为离座/目标丢失；
- 连续不稳定达到 `unstable_grace_frames`：认为大幅移动；
- 连续稳定达到 `stable_recovery_frames`：恢复正常。

### 8.3 反馈策略

`focus_guardian_node` 根据事件发布：

- LED 蓝色：准备、暂停；
- LED 绿色：专注正常；
- LED 红色：离座、目标丢失或状态不稳定；
- TTS 提醒：例如“视觉跟踪连续丢失目标，专注计时已暂停。”；
- focus event：记录事件类型、严重程度、文案和 snapshot path；
- 结束总结：目标分钟、有效分钟、离座次数、状态不稳次数、评分。

## 9. 配置项

配置集中由：

```text
pi_voice_terminal/core/config.py
```

从环境变量读取。示例配置在：

```text
.env.example
compose.yaml
```

关键配置：

### 9.1 音频

```text
AUDIO_CAPTURE_DEVICE
AUDIO_PLAYBACK_DEVICE
AUDIO_CAPTURE_SOURCE_SAMPLE_RATE_HZ
AUDIO_CAPTURE_SOURCE_CHANNELS
AUDIO_CAPTURE_SOURCE_SAMPLE_FORMAT
AUDIO_CAPTURE_CHANNEL_SELECT
AUDIO_SAMPLE_RATE_HZ
AUDIO_CHANNELS
```

### 9.2 VAD 和唤醒

```text
ASSISTANT_VAD_ENGINE
ASSISTANT_WEBRTC_VAD_MODE
ASSISTANT_WAKE_WORD_ENABLED
ASSISTANT_WAKE_WORD_ENGINE
ASSISTANT_WAKE_WORD_PHRASE
ASSISTANT_WAKE_WORD_TEMPLATE_DIR
ASSISTANT_WAKE_WORD_KWS_THRESHOLD
ASSISTANT_WAKE_ACK_ENABLED
ASSISTANT_WAKE_ACK_TEXT
```

### 9.3 ASR/LLM/TTS

```text
ASSISTANT_ASR_PROVIDER
WHISPER_BASE_URL
QWEN_ASR_API_KEY
GROK2API_BASE_URL
GROK2API_API_KEY
GROK2API_MODEL
ASSISTANT_TTS_PROVIDER
QWEN_TTS_API_KEY
PIPER_BASE_URL
```

### 9.4 专注和视觉

```text
ASSISTANT_FOCUS_ENABLED
ASSISTANT_FOCUS_DEFAULT_MINUTES
ASSISTANT_FOCUS_POMODORO_MINUTES
ASSISTANT_FOCUS_AWAY_GRACE_SECONDS
ASSISTANT_FOCUS_RECOVERY_SECONDS
ASSISTANT_FOCUS_CAMERA_INDEX
ASSISTANT_FOCUS_CAMERA_WIDTH
ASSISTANT_FOCUS_CAMERA_HEIGHT
ASSISTANT_FOCUS_CAMERA_FPS
ASSISTANT_TRACKING_PAN_GPIO_PIN
ASSISTANT_TRACKING_TILT_GPIO_PIN
ASSISTANT_TRACKING_USE_PIGPIO
ASSISTANT_TRACKING_MODEL_PATH
ASSISTANT_TRACKING_LABELS_PATH
ASSISTANT_TRACKING_DETECTION_THRESHOLD
ASSISTANT_TRACKING_PAN_KP
ASSISTANT_TRACKING_TILT_KP
ASSISTANT_TRACKING_PAN_DEADBAND_PX
ASSISTANT_TRACKING_TILT_DEADBAND_PX
```

### 9.5 GPIO LED

```text
ASSISTANT_LED_RED_GPIO_PIN
ASSISTANT_LED_GREEN_GPIO_PIN
ASSISTANT_LED_BLUE_GPIO_PIN
ASSISTANT_LED_DEFAULT_COLOR
ASSISTANT_LED_ACTIVE_HIGH
```

注意：`.env.example` 中 LED 绿/蓝脚位和 `README.md` 中部分说明存在顺序差异，实际运行以环境变量和 `config.py` 读取结果为准。交接实机时应按实际接线统一确认。

## 10. 部署和运行

### 10.1 本地开发检查

```bash
PATH=$HOME/.local/bin:$PATH uv sync --dev
make check
```

### 10.2 树莓派 Docker Compose 启动

```bash
cp .env.example .env
docker compose up --build
```

`compose.yaml` 会启动：

- `ros2_app`：ROS2 主应用；
- `whisper_local`：本地 whisper 服务；
- `piper_local`：本地 Piper 服务。

容器挂载：

- `/dev/snd`：音频设备；
- `/dev/gpiomem`：GPIO；
- `/dev/video0`：USB 摄像头；
- `./ros2_ws:/workspace/ros2_ws`；
- `./logs:/workspace/logs`；
- `./models:/models`；
- `./state:/workspace/state`。

### 10.3 手动触发录音

```bash
source /opt/ros/jazzy/setup.bash
cd /workspace/ros2_ws
source install/setup.bash

ros2 service call /assistant/capture_audio std_srvs/srv/Trigger "{}"
```

### 10.4 手动发布专注命令

```bash
ros2 topic pub --once /assistant/focus_command std_msgs/msg/String \
  "{data: '{\"command\":\"start\",\"created_at_ms\":1710000000000,\"duration_minutes\":25,\"mode\":\"pomodoro\"}'}"
```

## 11. 运行日志和数据

重要输出：

- `logs/audio/raw/`：普通采集音频；
- `logs/audio/segments/`：唤醒后分段音频；
- `logs/wake_word/`：唤醒候选音频；
- `logs/wake_word_templates/`：模板唤醒样本；
- `logs/tts/`：TTS 合成音频；
- `logs/tool_hub_audit.jsonl`：工具执行审计；
- `logs/focus_sessions.jsonl`：专注会话总结。

展示或排障时，建议重点看：

- `/assistant/state`
- `/assistant/asr_text`
- `/assistant/dialog_reply`
- `/assistant/action_result`
- `/assistant/playback_state`
- `/assistant/tracking_state`
- `/assistant/focus_state`
- `/assistant/focus_event`

## 12. 测试覆盖

测试目录：

```text
tests/
```

当前覆盖点包括：

- 架构层约束；
- 音频处理；
- 客户端和 envelope；
- 状态机；
- 设备认证；
- 专注功能；
- KWS；
- live ASR；
- 本地动作执行；
- MCP Server；
- 播放控制；
- 协议连接器；
- 运行拓扑；
- TTS Bridge；
- VAD Frontend；
- Wake Word。

常用命令：

```bash
make check
```

## 13. 接手开发建议

### 13.1 优先确认实机环境

先确认：

- `arecord -l` 和 `aplay -l` 中的设备名；
- `/dev/video0` 是否存在；
- GPIO LED 接线是否和 `.env` 一致；
- Pan/Tilt 舵机是否接到 GPIO12/GPIO23；
- `pigpio` 是否启用，如果使用 `ASSISTANT_TRACKING_USE_PIGPIO=true`；
- TFLite 模型和 labels 文件是否存在；
- Qwen/Grok/OpenAI-compatible API Key 是否配置。

### 13.2 优先跑通最小演示链路

建议按顺序验证：

1. Docker Compose 能启动；
2. `/assistant/capture_audio` 能采到语音；
3. `/assistant/asr_text` 有文字；
4. `/assistant/tts_text` 能播报；
5. `set_led` 能控制 LED；
6. `vision_tracking_node` 能打开摄像头；
7. `tracking_state` 能看到 person/face；
8. “开始专注”能触发 `focus_state`；
9. 离开画面能触发 `focus_event` 和红灯/语音提醒。

### 13.3 适合后续扩展的方向

- 增加屏幕或表情矩阵，增强情感陪伴反馈；
- 增加手机托架检测，把 `focus_sensor_node` 加入默认 launch；
- 增加更多专注策略，例如休息提醒、每日统计、连续学习成就；
- 接入更稳定的本地 KWS 模型，减少唤醒误触发；
- 为视觉节点增加 snapshot 输出，方便 PPT 展示检测效果；
- 增加 Web 管理页或手机端状态页；
- 增加更多 MCP 工具，让远端 Agent 安全调用设备能力。

## 14. 已知风险

- 音频设备名高度依赖具体声卡，迁移硬件时需要重新配置。
- 视觉模型路径当前默认指向本机实验目录，交接前应复制到项目 `models/` 下并更新 `.env`。
- 舵机角度、方向、增益需要在真实桌面上调参，否则可能反向或抖动。
- Qwen ASR/TTS 和 LLM provider 依赖网络和 API Key，展示前要准备离线兜底。
- ROS2 Topic 使用 JSON String，字段变更时需要保持 envelope 兼容。
- 当前默认 launch 未包含 `focus_sensor_node`，如果要展示手机托架/距离传感器，需要单独启动或改拓扑。
