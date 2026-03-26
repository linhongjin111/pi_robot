# 为什么本地 `whisper.cpp` 服务要支持镜像源

## 这次解决的是什么问题

项目规划里，本地 ASR 选择的是：

- `whisper.cpp`

容器里的 `whisper_local` 原本直接从 GitHub 拉源码再编译。

但这台树莓派当前网络环境里，访问：

- `github.com`

会超时，结果是 Docker 构建卡在：

```text
git clone https://github.com/ggml-org/whisper.cpp.git
```

这会直接让本地 ASR 服务起不来，后面的：

- `audio_segment -> asr_bridge -> openclaw_bridge`

整段都没法验证。

## 这次怎么改的

我没有改 `whisper.cpp` 方案本身，而是把源码地址做成可配置参数，并给它一个当前机器可达的默认值：

```dockerfile
ARG WHISPER_REPO_URL=https://gitee.com/mirrors/whisper.cpp.git
```

然后构建时改成：

```dockerfile
git clone --depth 1 ${WHISPER_REPO_URL} whisper.cpp
```

这样做的意义是：

- 保留原来的 `whisper.cpp` 技术路线
- 适配你现在这台树莓派的实际网络环境
- 以后如果 GitHub 可达，也能很容易切回官方源

## 为什么这里要做成可配置，而不是写死一个地址

因为“拉源码的地址”属于构建环境问题，不属于业务逻辑。

如果把它硬编码成某个私有镜像或临时地址，后面换环境又会重新踩坑。

做成 `ARG` 的好处是：

- 默认值能解决当前机器的问题
- 镜像源本身仍然是一个可替换的构建参数
- 不会污染应用层代码

这是一种典型的“把环境差异关进构建层”的做法。

## 相关基础知识

## 1. 为什么 `whisper_local` 要单独做成容器

这个项目里把 `whisper.cpp` 单独拆成服务，是为了让：

- 模型常驻内存
- ASR 依赖和 ROS2 主容器解耦
- 调参和升级更简单

所以这里的关键点不是“能不能在本机跑个命令”，而是“能不能稳定作为本地 HTTP ASR sidecar”。

## 2. 为什么这次不改成别的 ASR 框架

当前项目规划已经明确是：

- 本地 `whisper.cpp`
- 远端只保留 LLM provider

如果只是因为源码地址拉不到，就临时改成另一套 ASR，工程路线会被打乱。

更合理的处理方式是：

- 保持既定 ASR 技术路线
- 修复构建链路

这样系统设计不会因为网络环境偶然变化而漂移。

## 3. 为什么 `audio_segment` 这条链路值得单独验证

真实完整链路里，语音会先经过：

1. 录音
2. VAD/截断
3. 生成短 WAV
4. `asr_bridge_node`
5. OpenClaw
6. 动作执行
7. TTS

这次系统声卡还没完全恢复，所以我先用一段合成测试 WAV 去验证：

- `audio_segment -> whisper_local -> asr_bridge -> openclaw -> action_executor -> tts_bridge`

这样可以把“ASR 服务可用”和“声卡驱动没起来”这两个问题分开。

## 这次的实测结果

### 1. `whisper_local` 已成功启动

日志里可以看到：

- 成功加载 `ggml-base.bin`
- 线程数是 `2`
- HTTP 服务已能处理 `/inference`

### 2. 直连 `/inference` 已返回中文转写

我用本地 `Piper` 先合成了两段测试语音：

- `打开绿色LED`
- `打开绿灯`

然后发给 `whisper_local`，都拿到了中文转写结果。

其中“打开绿灯”的识别结果是：

```json
{"text":"打开绿灯\n"}
```

### 3. `audio_segment` 入口已经打通到动作执行

我再把 `open-green-light.wav` 从 ROS2 的 `audio_segment` 入口送进系统，最终日志结果是：

- `asr text_chars = 4`
- `dialog action_count = 1`
- `action_execution ok = true`
- receipt:
  - `rgb led green on via GPIO17/GPIO27/GPIO22`

这说明：

- 本地 ASR 已经不是“单独服务能跑”，而是已经接进主链路
- OpenClaw 能根据 ASR 文本返回结构化动作
- GPIO 动作可以被语音链路直接驱动

当前剩余失败点只在：

- `aplay` 找不到 `sndrpigooglevoi`

也就是系统声卡 overlay 还没真正加载。

## 面试时怎么讲

你可以这样说：

“我在树莓派上把 `whisper.cpp` 做成了独立本地 ASR 容器，但实测发现当前网络环境访问 GitHub 超时，导致镜像构建卡在源码拉取。我没有改掉 `whisper.cpp` 方案，而是把源码地址做成可配置构建参数，默认使用当前网络可达的镜像源，先把本地 ASR 服务稳定拉起来。之后我又用合成测试音频从 `audio_segment` 入口走完整条链路，验证了 `ASR -> OpenClaw -> GPIO -> TTS` 的软件闭环，把网络构建问题和声卡驱动问题彻底分开。” 
