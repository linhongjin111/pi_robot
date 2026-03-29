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
 -> wake_word_node
 -> session_orchestrator_node
 -> audio_frontend_node
 -> llm_router_node / tool_hub_node
 -> tts_bridge_node
 -> Speaker

ROS2 metrics:
 -> metrics_node
```

系统职责划分：

- `ROS2`：统一运行时、本地控制面、状态机、容错、监控
- `grok2api`：本地 OpenAI 兼容网关，负责对接 Grok 上游接口
- `LLM provider`：远端推理
- `whisper.cpp`：本地 ASR
- `Piper`：本地 TTS
- `Device MCP`：设备侧工具注册与本地外设执行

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
- [x] ASR / OpenClaw / Piper 真实桥接实现
- [x] 状态流、动作执行和基础指标链路
- [x] 本地固定时长录音入口
- [x] 轻量 WAV 能量阈值 VAD 裁剪
- [x] 常驻唤醒词监听
- [x] 唤醒后持续监听直到说话结束
- [x] GPIO RGB LED 本地执行
- [x] 小智式统一运行时节点
- [x] 设备侧 MCP 工具注册与 JSON-RPC 入口
- [x] 增量文本消费与按句边播
- [x] Whisper / Piper 本地 websocket 流式链路
- [x] 手动录音入口改为实时端点采集
- [ ] 舵机实机驱动接线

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

当前默认架构已经实现：

- Compose 和容器骨架
- ROS2 Python 包结构与分层运行时节点
- 单会话状态机核心
- `/assistant/capture_audio` 录音服务
- 常驻唤醒词监听节点
- `Audio Frontend / Session Orchestrator / LLM Router / Tool Hub / TTS Bridge` 默认多节点拓扑
- Whisper / OpenClaw / Piper 桥接客户端
- 统一能力注册、Tool Hub、Board Profile 与设备适配层
- 设备侧 MCP 工具层与 `/assistant/mcp_request` / `/assistant/mcp_response`
- 白名单技能契约，以及 `query_status` / `set_volume` / `set_led(RGB)` 的本地执行
- 基于 ROS2 topics 的分层主链路入口与 launch 文件
- Compose 下 `ROS2 + whisper.cpp + Piper` 启动，本地 `OpenClaw Gateway` 作为宿主机或可选容器依赖接入

## Manual Flow

当前默认启动已经切到：

```text
wake_word_node
-> session_orchestrator_node
-> audio_frontend_node
-> llm_router_node
-> tool_hub_node
-> tts_bridge_node
-> metrics_node
```

旧的 `audio_io_node / wake_vad_node / asr_bridge_node / openclaw_bridge_node / action_executor_node / session_manager_node` 仍保留在仓库里，方便对照和回退，但不再是默认热路径。

当前版本默认走的是“唤醒前端 -> 会话编排 -> 音频前端 -> LLM/Tool Hub -> TTS/播放”的分层主链路。

如果启用了常驻唤醒词，默认短语是 `小派`。当前流程已经支持两阶段：

```text
Mic 常驻监听
-> 轻量能量阈值分段
-> Whisper 识别短句
-> 命中 "小派"
-> 如果同一句里已经带命令，则去掉唤醒词后直接进入 /assistant/asr_text
-> 如果只是说了唤醒词，则继续监听后续整句，直到检测到说话结束
-> 后续整句送入 /assistant/asr_text
-> grok2api / TTS 后续链路
```

如果树莓派已经接好麦克风，可以直接触发一次固定时长录音：

```bash
source /opt/ros/jazzy/setup.bash
cd /workspace/ros2_ws
source install/setup.bash

ros2 service call /assistant/capture_audio std_srvs/srv/Trigger "{}"
```

如果当前环境没有麦克风，也可以继续用文件方式手工注入到 VAD 入口：

```bash
source /opt/ros/jazzy/setup.bash
cd /workspace/ros2_ws
source install/setup.bash

ros2 topic pub --once /assistant/audio_capture std_msgs/msg/String \
  "{data: '{\"session_id\":\"demo-1\",\"file_path\":\"/workspace/state/demo.wav\",\"created_at_ms\":1710000000000,\"session_started_at_ms\":1710000000000,\"duration_ms\":2000,\"sample_rate_hz\":16000,\"channels\":1}'}"
```

也可以直接跳过录音/VAD，向最终音频片段入口注入：

```bash
source /opt/ros/jazzy/setup.bash
cd /workspace/ros2_ws
source install/setup.bash

ros2 topic pub --once /assistant/audio_segment std_msgs/msg/String \
  "{data: '{\"session_id\":\"demo-1\",\"file_path\":\"/workspace/state/demo.wav\",\"created_at_ms\":1710000000000,\"session_started_at_ms\":1710000000000,\"language\":\"zh\"}'}"
```

链路输出：

- `/assistant/audio_capture`
- `/assistant/audio_segment`
- `/assistant/wake_event`
- `/assistant/capture_request`
- `/assistant/asr_text`
- `/assistant/dialog_request`
- `/assistant/dialog_chunk`
- `/assistant/dialog_reply`
- `/assistant/tool_call`
- `/assistant/mcp_request`
- `/assistant/mcp_response`
- `/assistant/action_result`
- `/assistant/tts_text`
- `/assistant/playback_state`
- `/assistant/state`

说明：

- `voice_terminal_node` 现在是兼容宿主入口：它自己不再承载整条业务热路径，而是装配并托管 `wake_word_node / session_orchestrator_node / audio_frontend_node / llm_router_node / tool_hub_node / tts_bridge_node / metrics_node`
- 因此无论是 `ros2 launch pi_voice_terminal assistant.launch.py`，还是直接运行 `ros2 run pi_voice_terminal voice_terminal_node`，`ros2 node list` 看到的都会是分层后的多节点拓扑，而不是单个胖节点
- 默认运行时已经拆成 `wake_word_node / session_orchestrator_node / audio_frontend_node / llm_router_node / tool_hub_node / tts_bridge_node`
- 唤醒词默认优先走 `template_kws`，即“轻量 VAD 切候选段 + 本地模板 KWS 判定 + 后续整句采集”
- 候选段切分和会话期端点默认使用 `WebRTC VAD`，并在 VAD 前做一层本地频谱降噪
- 语音输入默认要求 `Whisper WS /ws` 流式链路可用，`audio_frontend_node` 会在采集窗口内直接发送 pre-roll 和实时帧
- 唤醒确认语会先通过 `tts_bridge_node` 播放完成，再由 `audio_frontend_node` 正式开始 follow-up capture，避免“还在播确认语就开始录音”的时序漂移
- 播放中如果再次说出唤醒词，系统会先中断当前播报，再直接切回新的会话采集
- 模板目录默认在 `logs/wake_word_templates/`；如果目录为空，系统会尝试从已有 `logs/wake_word/*.wav` 中筛出纯唤醒样本自动自举
- 本地动作执行已收敛到 `Tool Hub + Capability Registry + Board Profile + Adapter`，当前已支持 `query_status` / `set_volume` / `set_led`
- `set_led` 当前按 RGB LED 接线执行，默认 `Red=GPIO17 / Green=GPIO27 / Blue=GPIO22`
- `set_led.arguments.color` 是可选字段，支持 `red` / `green` / `blue`
- `servo_wave` 仍是待接 GPIO 的占位执行
- `tts_bridge_node` 会把合成音频写到 `logs/tts/`
- 普通聊天路径会增量消费 `OpenClaw` 文本流，并按句子切块后立即走 `Piper` 合成和 `aplay` 播放
- `/assistant/capture_audio` 现在由 `session_orchestrator_node` 受理，再转给 `audio_frontend_node`

## GPIO LED Test

当前 `set_led` 技能已经按你学科实践里的 RGB LED 接法接到了树莓派 GPIO。

参考 `/home/linalk/学科实践四/实验一/README.md` 和 `/home/linalk/学科实践四/实验一/rgb_breathing_toggle.py`，默认按下面连接：

- 红灯 -> `GPIO17`
- 绿灯 -> `GPIO27`
- 蓝灯 -> `GPIO22`
- RGB 模块公共 `GND` -> 树莓派 `GND`

如果你的模块是别的脚位，可以修改：

```bash
ASSISTANT_LED_RED_GPIO_PIN=17
ASSISTANT_LED_GREEN_GPIO_PIN=27
ASSISTANT_LED_BLUE_GPIO_PIN=22
ASSISTANT_LED_DEFAULT_COLOR=red
ASSISTANT_LED_ACTIVE_HIGH=true
```

在 `ros2_app` 跑起来后，可以直接注入一个动作测试亮绿灯：

```bash
source /opt/ros/jazzy/setup.bash
cd /workspace/ros2_ws
source install/setup.bash

ros2 topic pub --once /assistant/dialog_reply std_msgs/msg/String \
  "{data: '{\"session_id\":\"led-demo\",\"reply_text\":\"测试亮绿灯\",\"created_at_ms\":1710000000000,\"session_started_at_ms\":1710000000000,\"latency_ms\":10,\"actions\":[{\"name\":\"set_led\",\"arguments\":{\"on\":true,\"color\":\"green\"}}]}'}"
```

关灯时把 `true` 改成 `false` 即可。若不传 `color`，系统会使用 `ASSISTANT_LED_DEFAULT_COLOR`。

## Raspberry Pi Audio Device

当前 `INMP441 + I2S` 功放这套接线，建议把应用层显式绑到 `Google voiceHAT` 这张 ALSA 卡：

```bash
AUDIO_CAPTURE_DEVICE=hw:CARD=sndrpigooglevoi,DEV=0
AUDIO_PLAYBACK_DEVICE=plughw:CARD=sndrpigooglevoi,DEV=0
AUDIO_CAPTURE_SOURCE_SAMPLE_RATE_HZ=48000
AUDIO_CAPTURE_SOURCE_CHANNELS=2
AUDIO_CAPTURE_SOURCE_SAMPLE_FORMAT=S32_LE
AUDIO_CAPTURE_CHANNEL_SELECT=left
```

这样 `arecord` / `aplay` 会固定走 I2S 麦克风和 I2S 功放，不会误用 HDMI 或 3.5mm 输出。
这里录音建议直接走 `hw:`，因为 `INMP441` 的原始输入是 `48k / 32bit / stereo slot`，应用会显式提取左声道并转换成 `16k / mono` 给 VAD/ASR。播放继续走 `plughw:`，让 ALSA 负责把 Piper 输出适配到 I2S 功放。

## Provider Config

当前默认 LLM 网关改为本机 `grok2api`：

- `ros2_app` 通过 `GROK2API_BASE_URL` 连接本机 `grok2api`
- 使用 `GROK2API_API_KEY` 或 `GROK2API_API_KEY_FILE` 做 Bearer 认证
- 默认模型通过 `GROK2API_MODEL` 指定，默认值是 `grok-4.20-beta`

## Reference Links

- grok2api 项目文档：`../grok2api/readme.md`
- grok2api 树莓派部署文档：`../grok2api/docs/raspberry-pi-deploy.md`
- ROS 2 Jazzy on Raspberry Pi：<https://docs.ros.org/en/jazzy/How-To-Guides/Installing-on-Raspberry-Pi.html>
- whisper.cpp：<https://github.com/ggml-org/whisper.cpp>
- Piper：<https://github.com/OHF-Voice/piper1-gpl>
