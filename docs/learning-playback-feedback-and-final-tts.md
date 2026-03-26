# 播报回灌抑制与只播最终回复

## 这次解决了什么

这次处理的是两个强相关问题：

1. 设备在你没说话时还会继续自己说话
2. 有时候模型的思考或中间流式文本也会被播出来

根因不是单点故障，而是两段链路叠加：

```text
TTS 播报
-> 麦克风重新收进音箱内容
-> wake_word_node 误判成新一轮唤醒
-> OpenClaw 再次生成回复
-> TTS 再播
-> 形成自激回环
```

同时，OpenClaw 桥接层之前会把 `assistant` 流里的文本碎片直接拼成 `reply_text`，所以如果流里混进了：

- `<think>...</think>`
- “思考：……”
- “让我先分析一下……”

这些内容也会被送去 TTS。

## 这次排查到的直接证据

最近日志里出现了这样的链路：

- 先进入 `playback state=playing`
- 紧接着 `wake_word_node` 又检测到新唤醒
- 匹配到的居然是 `matched_phrase='我怕'`
- 后面的文本是“帮你打开绿色的东西”“要先了解一下你的意思”这类明显像刚刚 TTS 播出来的话

这说明：

- 麦克风本身没坏
- 唤醒词本身也不是单独坏了
- 真正的问题是“播报内容被麦克风回收，再被文本唤醒层误判”

## 这次怎么修

### 1. 播报期间禁止唤醒检测

`wake_word_node` 现在订阅了：

- `/assistant/tts_text`
- `/assistant/playback_state`

当收到新的 TTS 请求时，会先进入抑制状态。

之后再根据播放状态：

- `synthesized`
- `playing`

继续保持禁听。

当收到：

- `completed`
- `failed`

时，不会马上恢复，而是继续保留一段冷却窗口。

当前参数是：

```text
ASSISTANT_WAKE_WORD_PLAYBACK_SUPPRESS_MS=2000
```

也就是：

- 播报期间不做唤醒判定
- 播报结束后再多等 2 秒

这能把绝大多数音箱尾音、房间回声和麦克风回灌压掉。

### 2. 禁止过短别名参与匹配

之前为了提高命中率，加过像：

- `我怕`
- `好拍`

这种两字近音别名。

这会在真实环境里产生一个严重副作用：

- 很多正常句子的开头都有可能被 Whisper 听成两字近音
- 结果被当成唤醒词

所以这次把规则收紧成：

```text
过短别名不会进入唤醒候选
```

也就是说，唤醒容错继续保留，但不会再让两字短别名无限放大误触发。

### 3. TTS 只播最终结果

桥接层现在新增了回复清洗逻辑：

- 优先提取结构化 JSON 里的 `reply_text`
- 去掉 `<think>...</think>`
- 如果出现 `最终回答：` / `最终答案：`，只保留后面的最终文本
- 过滤以“思考”“分析”“让我先”“我先”开头的中间推理行

这样 TTS 最终拿到的不是“流式过程文本”，而是更接近：

```text
最终可播报结果
```

## 这次改了哪些代码

核心文件：

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`

### `wake_word_node.py`

这里增加了：

- 在 `TTS request` 阶段提前进入抑制
- 对 `/assistant/playback_state` 的订阅
- 播报活动状态追踪
- 播报完成后的额外冷却期
- 在采集循环里直接丢弃抑制窗口内音频

### `wake_word.py`

这里把过短别名从候选集合里过滤掉，避免 `我怕`、`好拍` 这类短词重新引入误触发。

### `clients.py`

这里新增了 `sanitize_spoken_reply_text()`，专门把原始模型回复清洗成更适合 TTS 的最终文本。

### `openclaw_bridge_node.py`

这里把原始 `result.reply_text` 先清洗，再进入 `DialogReplyEnvelope`。

所以从这一版开始，后面的：

- 动作执行节点
- TTS 节点

拿到的都是“已经清洗后的最终回复”。

## 这次背后的基础知识

### 1. 回声回灌

只要麦克风和音箱同时开着，而且没有声学回声消除，系统就很容易把自己播出来的声音重新录进去。

这在语音系统里叫：

`playback feedback` 或 `acoustic feedback`

在没有专用 AEC 的情况下，最便宜、最稳的工程办法之一就是：

`播报时先暂停唤醒检测`

### 2. 端侧系统里的“只播最终结果”

LLM / agent 系统里通常会有：

- 中间流式文本
- 工具调用文本
- 最终回答文本

如果桥接层不区分这些层次，就会把“给人看调试过程的文本”和“给人听最终结果的文本”混在一起。

所以语音系统需要明确区分：

- 展示文本
- 控制文本
- 可播报文本

这次做的就是把“可播报文本”单独收敛出来。

## 面试时怎么讲

你可以这样说：

“我在树莓派端侧语音助手联调时遇到过一个典型问题：设备会把自己的播报重新收进麦克风，然后被唤醒词模块误判成新一轮指令，形成自激回环。后来我在 ROS2 控制面里让常驻唤醒节点订阅播放状态，在播报期间和播报结束后的短冷却窗口里抑制唤醒检测；同时在 OpenClaw 桥接层增加了可播报文本清洗，只把最终回复送给 TTS，不让中间思考过程进入语音播报链路。” 

这段话能体现：

- 你理解真实语音系统的闭环问题
- 你能从日志定位自激回环
- 你会用低成本工程方案先把问题压住

## 后面还能怎么继续增强

如果后面继续做稳定性升级，优先顺序是：

1. 给功放 `SD` 加 GPIO 静音控制
2. 在播报前后增加提示音和灯态联动
3. 引入真正的 AEC / 回声消除
4. 分离“显示给人看的文本”和“播报给人听的文本”协议字段
