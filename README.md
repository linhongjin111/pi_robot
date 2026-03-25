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
- [x] ASR / OpenClaw / Piper 真实桥接实现
- [x] 状态流、动作执行和基础指标链路
- [x] 本地固定时长录音入口
- [x] 轻量 WAV 能量阈值 VAD 裁剪
- [x] 常驻唤醒词监听
- [x] 唤醒后持续监听直到说话结束
- [x] GPIO RGB LED 本地执行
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

当前仓库已经实现：

- Compose 和容器骨架
- ROS2 Python 包结构
- 单会话状态机核心
- `/assistant/capture_audio` 录音服务
- 轻量本地 VAD 文件裁剪
- 常驻唤醒词监听与唤醒词后文本直达对话链路
- 唤醒后会话式持续监听，结束点后再送 ASR/OpenClaw/TTS
- Whisper / OpenClaw / Piper 桥接客户端
- 白名单技能契约，以及 `query_status` / `set_volume` / `set_led(RGB)` 的本地执行
- 基于 ROS2 topics 的主链路节点入口与 launch 文件
- Compose 下 `OpenClaw Gateway + DeepSeek` 启动自举

## Manual Flow

当前版本已经能走通“本地录音 -> VAD 裁剪 -> ASR -> OpenClaw -> 动作执行 -> TTS WAV 输出”的主链路。

如果启用了常驻唤醒词，默认短语是 `小派`。当前流程已经支持两阶段：

```text
Mic 常驻监听
-> 轻量能量阈值分段
-> Whisper 识别短句
-> 命中 "小派"
-> 如果同一句里已经带命令，则去掉唤醒词后直接进入 /assistant/asr_text
-> 如果只是说了唤醒词，则继续监听后续整句，直到检测到说话结束
-> 后续整句送入 /assistant/asr_text
-> OpenClaw / TTS 后续链路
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
- `/assistant/asr_text`
- `/assistant/dialog_reply`
- `/assistant/action_result`
- `/assistant/tts_text`
- `/assistant/playback_state`
- `/assistant/state`

说明：

- `audio_io_node` 当前是固定录音时长模式，不是按键按下/松开模式
- `wake_vad_node` 当前使用轻量 RMS 阈值裁剪，不含唤醒词
- `wake_word_node` 当前是“轻量 VAD + Whisper 文本匹配 + 后续整句采集”方案，不是专用唤醒词模型
- `action_executor_node` 当前已支持本地 `query_status` / `set_volume` / `set_led`
- `set_led` 当前按 RGB LED 接线执行，默认 `Red=GPIO17 / Green=GPIO27 / Blue=GPIO22`
- `set_led.arguments.color` 是可选字段，支持 `red` / `green` / `blue`
- `servo_wave` 仍是待接 GPIO 的占位执行
- `tts_bridge_node` 会把合成音频写到 `logs/tts/`
- 当前更适合先说唤醒词，再说指令；后续仍可升级到专用 wake word engine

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

当前默认远端模型提供方按 `DeepSeek` 准备：

- 宿主机 `OpenClaw` 使用 `~/.openclaw/.env` 中的 `DEEPSEEK_API_KEY`
- Compose 里的 `openclaw_gateway` 会在启动时把 `DEEPSEEK_API_KEY` 写入 `state/openclaw/.env`
- 默认主模型是 `deepseek/deepseek-chat`

## Reference Links

- OpenClaw 安装与平台文档：<https://docs.openclaw.ai/install/index>
- OpenClaw Raspberry Pi：<https://docs.openclaw.ai/install/raspberry-pi>
- OpenClaw Gateway 协议：<https://docs.openclaw.ai/gateway/protocol>
- OpenClaw Skills：<https://docs.openclaw.ai/tools/skills>
- ROS 2 Jazzy on Raspberry Pi：<https://docs.ros.org/en/jazzy/How-To-Guides/Installing-on-Raspberry-Pi.html>
- whisper.cpp：<https://github.com/ggml-org/whisper.cpp>
- Piper：<https://github.com/OHF-Voice/piper1-gpl>
