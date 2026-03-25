# 常驻唤醒词实现笔记

## 这次实现了什么

这次没有直接引入专用唤醒词模型，而是先做了一版更适合 `Raspberry Pi 4` 的工程方案：

```text
持续录音
-> 轻量能量阈值分段
-> Whisper 识别短句
-> 命中唤醒词
-> 去掉唤醒词
-> 直接进入对话链路
```

默认唤醒词是 `小派`。

## 为什么先这样做

原因很直接：

- 现有项目已经有 `whisper.cpp`
- 树莓派资源有限，先复用现有 ASR 比额外上一个唤醒词引擎更容易跑通
- 这样你可以先把“常驻监听”这个面试重点讲清楚，再视性能情况升级为 `openWakeWord`

这是一种典型的工程取舍：

- 先做能工作的版本
- 再做更优的版本

## 代码结构

本次核心代码在这些位置：

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/audio.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_manager_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`

## 核心实现思路

### 1. 常驻音频监听

用 `arecord` 持续从 ALSA 设备读 `16kHz / mono / 16-bit PCM` 原始音频流。

为什么用 `arecord`：

- Raspberry Pi OS 原生可用
- 不需要额外装 `PyAudio`
- 容器里已经装了 ALSA 工具，部署更稳

### 2. 轻量 VAD

对原始音频按固定帧切块，计算每个窗口的 `RMS` 能量。

基础知识：

- `RMS` 可以理解成一小段音频的“有效响度”
- 安静段 `RMS` 很低
- 人声段 `RMS` 明显更高

如果某段窗口超过阈值，就认为进入了语音段；连续静音超过一定数量窗口，就认为一句话结束。

### 3. 唤醒词判断

把每个语音段写成短 WAV，然后交给 `whisper.cpp` 做识别。

如果识别文本以唤醒词开头，例如：

- `小派，打开灯`
- `小派 打开风扇`

就把唤醒词剥掉，只保留真正的命令文本，例如：

- `打开灯`
- `打开风扇`

然后直接发布到 `/assistant/asr_text`。

### 4. 为什么直接发 `/assistant/asr_text`

因为这样可以最大化复用你已经写好的后半段链路：

- `openclaw_bridge_node`
- `action_executor_node`
- `tts_bridge_node`
- `metrics_node`

这就是工程里常说的“接入点选在稳定接口上”。

## 状态机怎么兼容

原来状态机默认是：

```text
audio_capture -> audio_segment -> asr_text
```

现在唤醒词节点会直接产出 `asr_text`，所以我把 `session_manager_node` 改成了：

- 如果当前处于 `IDLE`
- 且直接收到 `asr_text`
- 就自动补齐：
  - `START_LISTENING`
  - `END_OF_SPEECH`
  - `START_ASR`
  - `ASR_COMPLETE`

这样整条链路仍然符合原来的状态机定义。

## 这版方案的优点

- 不新增重依赖
- 可以直接复用现有 `whisper.cpp`
- 部署简单
- 对面试讲解很友好，因为架构和取舍都很清晰

## 这版方案的局限

- 它不是专用唤醒词模型
- 会比真正的 wake word engine 更吃 ASR 资源
- 唤醒检测延迟取决于短句窗口大小
- 更适合短命令，不适合超长一句话

所以这版更准确的定位是：

`常驻唤醒词 MVP`

## 面试时可以怎么讲

你可以这样表述：

“我在树莓派上先实现了一版低依赖常驻唤醒方案。考虑到设备资源和已有链路，我没有一开始就引入独立唤醒词模型，而是采用 `持续录音 + 轻量能量阈值分段 + 本地 Whisper 短句识别 + 唤醒词文本匹配` 的方案，把去掉唤醒词后的文本直接注入 ROS2 对话链路。这样先把端侧常驻监听跑通，再根据性能和误唤醒情况决定是否升级到专用 wake word engine。” 

这段话的说服力来自三点：

- 你解释了为什么这样选
- 你说明了资源约束
- 你给出了后续升级路径

## 下一步怎么继续升级

后面可以继续做：

1. 把当前文本匹配唤醒升级成 `openWakeWord`
2. 让唤醒后进入真正的“会话录音模式”
3. 给唤醒词检测增加误触发统计
4. 做 1 小时以上常驻 soak test
