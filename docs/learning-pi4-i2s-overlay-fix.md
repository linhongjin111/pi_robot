# 为什么 Pi 4 上 I2S 接线对了，麦克风和功放还是不能用

## 这次真正修掉的是什么

你这次碰到的问题不是接线原理错，而是：

- `INMP441`
- `MAX98357A`

虽然已经接到了树莓派的 `I2S` 引脚上，但系统启动后并没有把它们注册成一张可用的 `ALSA` 声卡。

这也是为什么之前会出现两类现象：

- `wake_word_node` 一直报 `audio stream ended unexpectedly`
- `aplay` / `tts_bridge_node` 一直提示找不到 `sndrpigooglevoi`

也就是说，问题不在应用层，而在系统层的 `device tree overlay`。

## 为什么 ESP32 能“直接用”，树莓派不行

`ESP32` 上通常是你的固件直接配置：

- `I2S` 外设
- 时钟
- 采样率
- 引脚映射

所以它的“驱动”和“应用”基本在同一层。

树莓派不一样。树莓派跑的是 `Linux`，完整链路是：

1. `config.txt` 启用引脚复用和 overlay
2. 内核把 `I2S 控制器 + codec/mic/dac` 绑定成声卡
3. `ALSA` 暴露出声卡节点
4. 应用程序再通过 `arecord/aplay/ROS2` 去使用

所以树莓派上“线接好了”只代表第一步硬件连接完成，不代表系统已经把这套硬件变成可用声卡。

## 这次具体错在哪里

问题出在：

- `/boot/firmware/config.txt`

原来里面的：

```text
dtoverlay=googlevoicehat-soundcard
```

被放在了：

```text
[cm5]
```

这个分段下面。

但你的机器是：

- `Raspberry Pi 4`

不是 `CM5`，所以这条 overlay 配置在你机器上根本不会生效。

这会导致系统虽然打开了 `dtparam=i2s=on`，但没有把：

- CPU 侧 I2S 控制器
- 麦克风/功放声卡描述

组合成真正的 `ALSA` 声卡。

## 这次怎么修的

我做的修复很直接：

把：

```text
dtoverlay=googlevoicehat-soundcard
```

从 `[cm5]` 段移动到了：

```text
[all]
```

下面，然后重启树莓派。

修完之后，最关键的变化是：

`/proc/asound/cards` 里出现了：

```text
sndrpigooglevoi
```

并且容器里的：

- `aplay -l`
- `arecord -l`

都能看到这张声卡的 `playback` 和 `capture` 设备。

## 这次实测证明了什么

## 1. 功放播放恢复

我在 `ros2_app` 容器里直接播放已有 WAV：

```bash
aplay -q -D plughw:CARD=sndrpigooglevoi,DEV=0 ...
```

返回：

```text
playback_ok
```

说明功放输出链路已经恢复。

## 2. 麦克风设备恢复

修复后容器里的：

- `arecord -l`

已经能看到：

- `card 3`
- `capture 1`

而且我手工再开 `arecord` 时返回的是：

```text
Device or resource busy
```

这不是坏事，反而说明麦克风设备已经被常驻的 `wake_word_node` 成功占用了。

如果设备根本没起来，之前报的是：

- 读流直接结束
- 找不到设备

现在变成“设备忙”，说明采集端已经进入正常资源竞争状态。

## 3. 完整软件闭环已恢复

修完系统层之后，我重新做了一次完整闭环验证：

- `audio_segment`
- `whisper_local`
- `OpenClaw`
- `GPIO action`
- `Piper`
- `aplay`

最终日志结果是：

- `action_count = 1`
- `action_execution ok = true`
- `playback state = completed`

也就是说，之前失败的最后一段物理播放，现在已经真正成功完成。

## 相关基础知识

## 1. `dtoverlay` 是什么

`dtoverlay` 可以理解成：

- 给内核补一段硬件描述

它告诉系统：

- 哪些引脚切到什么复用功能
- 哪些音频器件挂在哪条总线上
- 它们应该组合成什么设备

没有正确的 overlay，Linux 看不到你的声卡。

## 2. 为什么 `/proc/asound/cards` 比 `GPIO` 更关键

对 `LED` 这类简单外设，看到 GPIO 能拉高拉低就行。

但对音频外设，真正的成功标准不是“线接到了”，而是：

- `/proc/asound/cards` 里有卡
- `/proc/asound/pcm` 里有 `playback/capture`
- `aplay/arecord` 能枚举和打开设备

这是 Linux 音频系统真正“通了”的标志。

## 3. 为什么这次修系统配置比改代码更重要

这次问题如果只盯着应用代码，会很容易误判成：

- `wake_word_node` 写错了
- `tts_bridge_node` 设备名错了
- Docker 挂载不对

但真正根因是：

- 系统没把 I2S 设备注册成声卡

这是典型的“硬件接线正确，但系统抽象层未建立”的问题。

## 面试时怎么讲

你可以这样说：

“我在树莓派 4 上接了 `INMP441` 和 `MAX98357A` 之后，最开始应用层一直报音频流异常和找不到播放设备。排查后我没有停留在 ROS2 节点层，而是往系统层看，发现 `googlevoicehat-soundcard` 的 overlay 被错误地放进了 `[cm5]` 段，导致在 Pi 4 上根本没有生效。把它移到 `[all]` 并重启后，系统成功注册出 `sndrpigooglevoi` 声卡，之后本地 ASR、GPIO 动作和 TTS 播放的完整链路就恢复了。” 

这段话能体现你有：

- Linux 设备层排障能力
- I2S/ALSA 基础理解
- 不把所有问题都误判成业务代码问题的工程判断
