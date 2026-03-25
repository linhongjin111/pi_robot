# 为什么要把 INMP441 的格式转换放到应用层

## 这次解决的是什么问题

树莓派把 `INMP441 + I2S 功放` 识别出来之后，系统里会同时存在多张声卡：

- HDMI
- 板载耳机
- I2S 声卡

如果应用继续使用默认设备名：

- `AUDIO_CAPTURE_DEVICE=default`
- `aplay` 不指定 `-D`

就可能出现：

- 录音从错误设备读取
- 播放跑到 HDMI
- 同一套代码在不同机器上表现不一致

所以这次把应用层改成了“显式指定 ALSA 设备”。

## 这次怎么做的

新增了一个配置项：

- `AUDIO_PLAYBACK_DEVICE`
- `AUDIO_CAPTURE_SOURCE_SAMPLE_RATE_HZ`
- `AUDIO_CAPTURE_SOURCE_CHANNELS`
- `AUDIO_CAPTURE_SOURCE_SAMPLE_FORMAT`
- `AUDIO_CAPTURE_CHANNEL_SELECT`

并把 TTS 播放从：

```bash
aplay file.wav
```

改成：

```bash
aplay -D <device> file.wav
```

同时把录音和播放拆成两种策略：

```bash
AUDIO_CAPTURE_DEVICE=hw:CARD=sndrpigooglevoi,DEV=0
AUDIO_PLAYBACK_DEVICE=plughw:CARD=sndrpigooglevoi,DEV=0
```

录音直接读取硬件原始格式：

- `48kHz`
- `S32_LE`
- `2 channel slot`

然后在应用里做两步转换：

- 提取 `left` 声道
- 下采样到 `16kHz / S16_LE / mono`

## 为什么不能把这件事全交给 ALSA

这次实测里，`arecord -D hw:3,0 -f S32_LE -r 48000 -c 2` 能拿到有效波形；
但改成 `plughw` 让 ALSA 自动转成 `16kHz / mono` 之后，录出来是全零。

也就是说：

- 播放链路适合用 `plughw`
- 录音链路不能依赖 `plughw` 自动转换

所以这次把格式转换收回到应用层，避免不同 ALSA 插件行为导致 VAD 和 ASR 直接失效。

## 这对唤醒词常驻监听意味着什么

常驻监听不再直接按 `16k / mono` 去读 ALSA 流，而是：

1. 从 `INMP441` 按原始 `48k / S32_LE / 2-channel` 读取窗口
2. 每个窗口先转成 `16k / mono`
3. 再做 RMS/VAD 和唤醒后的跟随录音

这样 `wake_word_node` 和 `audio_io_node` 使用的是同一套转换逻辑，不会一个节点能听到、另一个节点听不到。

## INMP441 为什么会只出现在左声道

`INMP441` 本质上是 I2S 数字麦克风，不直接输出模拟电压，而是把采样结果放进 I2S 的时隙里。

这里有三个关键点：

- `BCLK/SCK`：位时钟，决定一位一位怎么移出
- `WS/LRCK`：字选择信号，决定当前发的是 left slot 还是 right slot
- `SD`：串行数据线，麦克风把采样值从这里送出来

`INMP441` 上的 `LR` 引脚不是模拟左右声道，而是“我占 left slot 还是 right slot”的选择脚：

- `LR` 接地时，占 `left slot`
- `LR` 接高电平时，占 `right slot`

你这次接线里，`LR` 走的是左声道配置，所以 ALSA 看起来是双声道流，但实际上：

- 左声道有数据
- 右声道是空槽位，全零

这也是为什么项目里不能简单把它当成普通立体声麦克风来处理。

## 这次机器上的实测结果

我在树莓派上做了一次“功放播测试音 + INMP441 同时录音”的冒烟测试，结果符合上面的硬件原理：

- 原始采集文件大小：`1,152,000 bytes`
- 左声道样本数：`144000`
- 右声道样本数：`144000`
- 左声道非零样本：`143997`
- 右声道非零样本：`0`
- 转换后的 WAV：`16kHz / mono / 48000 frames`

结论很明确：

- I2S 设备绑定已经生效
- 麦克风确实在工作
- 项目里的“左声道提取 + 16k 单声道转换”逻辑是通的

## 面试时怎么讲

你可以这样说：

“INMP441 在树莓派上通过 I2S 进来时，底层拿到的是 48kHz、32bit、双声道 slot 格式，而且我的实测发现 ALSA 的 `plughw` 自动转单声道在这个设备上会失败，录出来全零。所以我把采集固定到 `hw:` 读取原始数据，再在应用层显式提取左声道并降采样到 16k 单声道，把 VAD、唤醒词和 ASR 统一到同一个输入标准；播放侧则继续用 `plughw` 交给 ALSA 做适配。” 
