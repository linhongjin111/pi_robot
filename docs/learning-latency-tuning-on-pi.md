# Pi 4 语音链路提速笔记

## 这次为什么会慢

树莓派这条链路的慢，不是单点问题，而是几段叠加：

- `wake_word_node` 需要等尾静音，原来固定多等 `1500ms`
- `whisper.cpp` 之前跑的是 `ggml-base.bin + 2 threads`
- `whisper-server` 之前按通用模式启动，解码搜索空间偏大
- `OpenClawGatewayClient` 在收到内容后还会再等一段空闲窗口，之前是 `2s`
- 发给 OpenClaw 的文本太“自由”，模型会输出解释性文本，既慢又不稳定

所以这次优化不是只改一个阈值，而是同时压 4 个地方。

## 我这次怎么做

### 1. 先从日志定位瓶颈

之前一轮真实日志里有两个关键数字：

- `ASR latency_ms = 20124`
- `dialog latency_ms = 21731`

这说明真正拖慢体验的是：

- 本地 ASR 太慢
- 远端 LLM 经 OpenClaw 的动作规划太慢

### 2. 把 Whisper 调成实时优先

这次做了三件事：

- 模型从 `base` 切到 `tiny`
- 线程从 `2` 提到 `3`
- server 启动参数改成更偏实时

现在 `whisper-server` 实际启动参数是：

```bash
--model /models/whisper/ggml-tiny.bin
--threads 3
--language zh
--no-timestamps
--suppress-nst
--best-of 1
--beam-size 1
--no-fallback
```

这些参数的作用：

- `--language zh`
  固定中文，不再做额外语言判断
- `--no-timestamps`
  只要文本，不算时间戳
- `--suppress-nst`
  抑制非语音 token，减少奇怪输出
- `--best-of 1` 和 `--beam-size 1`
  减少搜索宽度，换更快返回
- `--no-fallback`
  不走多轮温度回退，降低等待时间

### 3. 把固定等待时间收短

这次把两处“固定等待”压短了：

- `ASSISTANT_WAKE_WORD_TRAILING_SILENCE_MS: 1500 -> 1200`
- `OPENCLAW_IDLE_AFTER_CONTENT_MS: 2000 -> 600`

它们的本质都是“为了稳，多等一会儿”。问题是 Pi 端交互更看重响应感，所以要控制在合理范围，而不是一味保守。

### 4. 给 OpenClaw 一个紧凑的动作规划提示

之前直接把 ASR 文本发给 OpenClaw，模型容易：

- 先解释一堆过程
- 只回自然语言，不回结构化动作

现在会先包一层紧凑提示，明确要求：

- 不要思考过程
- 不要 Markdown
- 要么输出结构化 JSON 动作
- 要么输出 `actions: []` 的 JSON

这样做的收益：

- 返回更短，速度更快
- `actions` 命中更稳定
- 后续本地执行器更容易消费

## 这次验证结果

### Whisper 样本测速

我直接拿现有一段唤醒录音样本压到本地 `whisper`：

- 样本：`logs/wake_word/cee1c3329734463eb1a3d3b03c8dfa70.wav`
- 现在实测：`5.807s`

而之前真实链路日志里，同类 ASR 阶段是：

- `20.124s`

也就是说，本地 ASR 这段已经明显降下来了。

### OpenClaw 动作规划测速

这次直接单测一条动作请求：

- 输入：`打开绿灯`
- 返回耗时：`5044ms`
- 返回结果：

```json
{
  "reply_text": "好的，已帮你打开绿灯。",
  "actions": [
    {
      "name": "set_led",
      "arguments": {
        "on": true,
        "color": "green"
      }
    }
  ]
}
```

说明这次不是只提速了，还把结构化动作稳定性一起收紧了。

## 面试时可以怎么讲

你可以把这次优化讲成“边缘设备上的端到端时延治理”：

- 先通过分段指标定位瓶颈，不凭感觉乱改
- 对 ASR 用“小模型 + 更窄解码 + 固定语言”的实时化策略
- 对对话编排层减少空闲等待窗口
- 用结构化输出约束减少 LLM 无效 token
- 在保证功能完整的前提下，把交互链路从几十秒级压到更可用的范围

## 相关文件

- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
