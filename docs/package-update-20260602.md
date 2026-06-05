# 2026-06-02 打包更新说明

本文档说明本次重新打包相对于上次交接包 `/home/linalk/pi-voice-terminal-handover.zip` 的主要更新内容。上次交接包生成时间为 2026-05-31 18:33 左右，大小约 395K。本次更新重点不只是补文档，而是对语音交互、连续对话、工具调用、视觉/舵机控制和专注误触发防护做了一轮明显的业务增强。

## 1. 总体变化

本次相对上次包，主要新增和修改如下：

- 新增连续对话上下文能力：一次唤醒后可以自动进入后续监听，多轮共享短期上下文。
- 新增 `conversation_id` 和 `turn_index`，贯穿采音、ASR、LLM、TTS、播放状态等 envelope。
- 新增工具调用二阶段最终回答：模型只返回 tool call 时，系统先执行工具，再带工具回执请求 LLM 生成最终中文回答。
- 调整工具动作与语音回复关系：工具动作不再替代自然回答，点头/摇头/舵机动作作为附加动作执行。
- 增强唤醒确认语和采音时序：确认语播放完成并留出 drain 间隔后才开始录音，降低录到机器人自己声音的概率。
- 增强音频前端噪声门控：短噪声或播放残留不再轻易送入 ASR。
- 强化专注意图防误触发：学习/自习类普通表达不再自动映射成专注工具。
- 增强视觉/舵机能力：支持看着我/停止跟踪、点头/摇头语义动作、LiteRT TFLite 运行时、人脸作为专注默认跟踪目标。
- 新增和补充多项回归测试。
- 新增本说明文档，方便后续交接和做 PPT。

## 2. 新增文件

相对上次压缩包，本次源码包新增的关键文件包括：

- `docs/package-update-20260602.md`：本次更新说明。
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/conversation.py`：连续对话上下文、短期记忆、结束语识别和上下文消息清洗。
- `tests/test_audio_frontend_node.py`：音频前端唤醒确认、噪声门控等节点级测试。
- `docs/business-change-logs/20260531-192400__voice-endpointing-trailing-silence.md`
- `docs/business-change-logs/20260531-193635__servo-nod-shake-tools.md`
- `docs/business-change-logs/20260531-194601__servo-nod-gesture-tuning.md`
- `docs/business-change-logs/20260531-195635__streaming-tool-speech-dedup.md`
- `docs/business-change-logs/20260531-212037__watch-me-vision-tracking-tool.md`
- `docs/business-change-logs/20260531-213434__vision-tracking-litert-runtime-support.md`
- `docs/business-change-logs/20260531-215052__ros2-app-litert-dependency-install.md`
- `docs/business-change-logs/20260531-221704__tracking-stop-intent-precedence.md`
- `docs/business-change-logs/20260531-231246__local-intent-confidence-arbitration.md`
- `docs/business-change-logs/20260602-055133__focus-face-vision-tracking.md`
- `docs/business-change-logs/20260602-062152__continuous-conversation-context.md`
- `docs/business-change-logs/20260602-081551__continuous-conversation-playback-gating.md`
- `docs/business-change-logs/20260602-084048__wake-ack-playback-before-listening.md`
- `docs/business-change-logs/20260602-085636__focus-intent-asr-guard.md`
- `docs/business-change-logs/20260602-085922__voice-asr-fastpath-observability.md`
- `docs/business-change-logs/20260602-090548__audio-frontend-noise-gating.md`
- `docs/business-change-logs/20260602-093145__voice-tool-speech-action-decoupling.md`
- `docs/business-change-logs/20260602-094424__llm-answer-toolcall-prompt-guard.md`
- `docs/business-change-logs/20260602-100559__servo-tool-description-prompt-clarity.md`
- `docs/business-change-logs/20260602-100954__llm-no-hao-de-answer-rule.md`
- `docs/business-change-logs/20260602-102357__toolcall-only-reply-guard.md`
- `docs/business-change-logs/20260602-104155__two-stage-tool-call-final-answer.md`

## 3. 连续对话能力

### 3.1 从单轮问答变成多轮会话

上次打包时，语音助手更偏单轮交互：唤醒、听一句、回答一句、播放结束后回到 `IDLE`。

本次更新后，系统支持一次唤醒后的连续对话：

```text
唤醒
-> 用户第 1 轮提问
-> 助手回答
-> 播放完成后自动进入 follow-up 监听
-> 用户继续追问
-> LLM 带上下文回答
-> 达到结束条件后退出连续对话
```

连续对话退出条件包括：

- 用户说结束语，例如“先这样”“不用了”“结束对话”“再见”等；
- 连续多次没有听到有效语音；
- 达到最大轮数；
- 达到最大会话时长。

### 3.2 新增上下文字段

以下 envelope 新增 `conversation_id` 和 `turn_index`：

- `AudioCaptureEnvelope`
- `CaptureRequestEnvelope`
- `AudioSegmentEnvelope`
- `AsrTextEnvelope`
- `DialogRequestEnvelope`
- `DialogChunkEnvelope`
- `DialogReplyEnvelope`
- `TtsRequestEnvelope`
- `PlaybackStateEnvelope`

`DialogRequestEnvelope` 还新增：

- `context_messages`：传给 LLM 的最近上下文；
- `allow_tools`：是否允许本轮 LLM 请求携带 tools。

### 3.3 新增配置

`.env.example` 和 `compose.yaml` 中新增连续对话配置：

```text
ASSISTANT_CONTINUOUS_CONVERSATION_ENABLED
ASSISTANT_CONTINUOUS_FOLLOWUP_TIMEOUT_SECONDS
ASSISTANT_CONTINUOUS_MAX_TURNS
ASSISTANT_CONTINUOUS_MAX_SECONDS
ASSISTANT_CONTINUOUS_NO_SPEECH_LIMIT
ASSISTANT_CONTINUOUS_END_PHRASES
ASSISTANT_LLM_HISTORY_MAX_TURNS
```

## 4. 工具调用和语音回复更新

### 4.1 工具动作不再替代回答

上次包中，模型返回工具动作时，语音回复可能变成“好的”“正在点头”等动作确认，普通问答可能被动作替代。

本次更新后，系统明确要求：

- 天气、知识、闲聊、喜好等普通问题必须先自然回答；
- 点头、摇头、灯光、舵机等工具动作只能作为附加动作；
- 不允许用“好的”替代真实回答，除非用户只是要求执行明确设备动作。

### 4.2 工具动作和语音并行

`session_orchestrator_node` 的行为也做了调整：

- 收到带 `reply_text + actions` 的回复时，会同时发布 TTS 和 ToolCall；
- 工具执行成功后不再额外补播“好的”，避免重复播报或打断自然回答；
- 工具失败时仍会播报失败提示。

### 4.3 二阶段工具最终回答

本次新增标准 agent 风格的二阶段闭环：

```text
用户问题
-> LLM 返回 tool call 但没有文字
-> 本地先执行工具
-> 将工具回执作为上下文发起第二次 LLM 请求
-> 第二次请求 allow_tools=false
-> LLM 生成最终中文回答
-> TTS 播放最终回答
```

相关技术变化：

- `OpenClawChatRequest` 新增 `allow_tools`；
- `DialogRequestEnvelope` 新增 `allow_tools`；
- HTTP 请求在 `allow_tools=false` 时不再携带 `tools/tool_choice`；
- MCP、MQTT、Serial RPC、OpenClaw WS 等 connector 增加兼容参数。

## 5. 唤醒确认和音频前端更新

### 5.1 唤醒确认语播放完成后再监听

上次包中，唤醒确认语等待主要依赖文本长度估算，可能在真实播放未结束时就开始录音，导致 ASR 识别到机器人自己的“我在，请讲”。

本次更新后：

- Audio Frontend 会等待真实 `playback_state` terminal state；
- 对预置 WAV 估算更保守，默认至少等待 2.5 秒；
- 播放完成后额外等待约 250ms drain，再开始采集用户语音；
- 唤醒确认语也会透传 `conversation_id/turn_index`。

### 5.2 噪声门控更严格

音频前端新增：

```text
ASSISTANT_VAD_MIN_VOICE_MS
ASSISTANT_VAD_MIN_VOICE_RATIO
```

采集片段必须达到最小有效语音时长和有效语音比例后，才会送入 ASR。这样可以降低短噪声、扬声器残留、环境杂音触发 ASR 的概率。

### 5.3 ASR 提示词收紧

默认 `QWEN_ASR_PROMPT` 从“枚举开始专注/停止专注”等控制命令，改为要求按实际听到内容转写，不补全未听清的专注或番茄钟指令。

这项改动主要是为了降低误触发专注模式的风险。

## 6. 专注监督和视觉跟踪更新

### 6.1 专注默认跟踪目标改进

专注模式启动/恢复视觉跟踪时，新增：

```text
ASSISTANT_FOCUS_TRACKING_TARGET_LABEL
ASSISTANT_TRACKING_FACE_MODEL_PATH
```

专注模式可以默认使用 `face` 目标。视觉节点在 face 目标下优先尝试 OpenCV YuNet 人脸模型，模型不可用时回退到 Haar 人脸检测；原有 `person` 目标路径仍保留。

### 6.2 看着我/停止跟踪工具

新增可由 LLM function tools 或本地意图触发的跟踪工具：

- `start_tracking`
- `stop_tracking`

支持语义包括：

- “看着我”
- “跟踪我”
- “别看我”
- “停止跟踪”
- “不要看着我”

并修正了“停止看着我”这类否定表达被误判成启动跟踪的问题。

### 6.3 舵机点头/摇头语义工具

上次包中舵机主要是 `servo_wave` 泛化动作。本次相对上次包新增：

- `servo_nod`：上下点头；
- `servo_shake`：左右摇头；
- `servo_wave`：保留组合摆动。

同时调优了点头动作：

- 点头默认次数改为 2 次；
- 点头上下幅度增大；
- 仍受舵机角度边界保护。

后续又收紧了 function tool 描述，避免模型把 `servo_nod/servo_shake` 当成“是/否回答”的替代语义；它们现在只表示明确物理动作。

### 6.4 LiteRT 支持

视觉跟踪 TFLite 模型加载路径新增 `ai-edge-litert` Interpreter 兼容导入。`docker/ros2_app/Dockerfile` 增加 `ai-edge-litert==2.1.5` 安装，用于在树莓派容器内加载 `/models/tracking/detect.tflite`。

注意：本次源码压缩包仍按交接包策略排除了 `models/` 目录，因此模型文件不会随压缩包发送。如果接收方要实机运行视觉 TFLite 检测，需要额外提供模型文件或重新下载。

## 7. 本地意图和误触发防护

### 7.1 本地意图置信度仲裁

`LocalIntentFastPath` 增加候选动作评分逻辑，不再只要命中关键词就截走 ASR 文本。

新增信息包括：

- `confidence`
- `intent_type`
- `reasons`

系统会根据短句、命令性、疑问词、条件词、情感表达、否定表达等计算置信度。只有高置信明确命令才会本地执行，低置信表达继续交给 LLM。

### 7.2 专注意图触发词收紧

专注工具触发词从：

```text
专注 / 番茄钟 / 学习 / 自习
```

收紧为：

```text
专注 / 番茄钟
```

这样可以避免“我想学习一下”“自习室在哪里”等普通表达被误触发为开始专注。

### 7.3 ASR 和 fast-path 可观测性

`session_orchestrator_node` 新增运行日志：

- `asr_text`：记录 session、conversation、turn、trigger 和 ASR 原文；
- `local_fast_path_match`：记录命中的本地动作名和原始转写文本。

排查误触发时，不再需要只靠工具审计和音频文件反推。

## 8. 配置和环境变化

本次修改涉及：

- `.env.example`
- `compose.yaml`
- `docker/ros2_app/Dockerfile`
- `core/config.py`

新增/调整的关键配置包括：

- 连续对话配置；
- LLM 历史上下文轮数；
- VAD 最小有效语音时长和比例；
- Qwen ASR 默认提示词；
- 专注跟踪目标；
- 人脸模型路径；
- LiteRT 运行时依赖；
- 视觉模型默认路径调整。

交接实机运行时，重点确认：

- `.env` 中 API Key 不在压缩包内，需要接收方自行配置；
- `models/` 不在压缩包内，需要接收方另行准备 Whisper/Piper/KWS/视觉模型；
- 当前源码包保留 `.env.example` 作为配置模板。

## 9. 测试更新

本次新增和补充的测试覆盖：

- 连续对话 follow-up；
- 结束语退出连续对话；
- 上下文隔离；
- 唤醒确认语不会触发 follow-up；
- 唤醒确认语等待和上下文透传；
- 音频前端拒绝短噪声；
- 专注意图防误触发；
- ASR 原文和 local fast-path 日志；
- 工具动作不重复播报；
- 工具调用空文字回复防护；
- 二阶段工具调用最终回答；
- 舵机点头/摇头和工具描述约束；
- 跟踪启动/停止意图；
- LiteRT 视觉检测兼容路径。

涉及测试文件包括：

- `tests/test_architecture_layers.py`
- `tests/test_audio_frontend_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_contracts_and_state_machine.py`
- `tests/test_focus_feature.py`
- `tests/test_mcp_server.py`
- `tests/test_session_orchestrator_node.py`

## 10. 对 PPT 交接的表达建议

如果要在 PPT 中表达这次更新，可以概括为：

> 相比上一版，本次版本从“单轮语音控制机器人”升级为“可连续对话、带上下文记忆、工具动作不抢答、视觉跟踪更稳定、误触发防护更强”的桌面专注陪伴机器人。

推荐放在 PPT 的更新点：

1. 连续对话：一次唤醒后可多轮追问。
2. 上下文记忆：LLM 能看到最近几轮对话。
3. 工具调用升级：动作执行和自然回答解耦，支持工具回执后二次最终回答。
4. 专注更稳：ASR 不补全专注词，本地意图不把学习/自习误判为专注。
5. 音频更稳：确认语播放完再监听，噪声片段不进 ASR。
6. 机器人动作更丰富：点头、摇头、看着我、停止跟踪。
7. 视觉跟踪增强：face/person 双路径，支持 LiteRT。

## 11. 本次压缩包说明

本次重新打包仍采用交接源码包策略，排除以下内容：

- `.git/`
- `.venv/`
- `logs/`
- `models/`
- `state/`
- `.env`
- pytest/ruff 缓存
- ROS2 build/install/log 产物
- core dump

因此压缩包适合发送给他人阅读源码、文档、测试和制作 PPT；如果要实机运行，还需要另行准备模型文件、API Key、硬件接线和实际 `.env`。

