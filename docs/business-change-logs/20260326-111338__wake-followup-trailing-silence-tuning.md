# Business Change Record

- Timestamp: 2026-03-26 11:13:38 +0800
- Feature/Module: wake followup trailing silence tuning
- Summary: 将唤醒后跟随录音的尾静音窗口从 `320ms` 提高到 `1500ms`，减少用户在唤醒词后自然停顿时被提前截断的问题。

## Change Direction
- From: 唤醒词命中后，后续语音采集只允许约 `320ms` 的连续静音，用户在“先说唤醒词，再说命令”的自然停顿里容易被系统提前判定结束。
- To: 唤醒词命中后，后续语音采集允许最多 `1500ms` 的连续静音，更适合两阶段交互，能更稳地等待用户把完整命令说完。

## Key Changes
- 将运行环境中的 `ASSISTANT_WAKE_WORD_TRAILING_SILENCE_MS` 显式设为 `1500`。
- 同步调整 Compose 和 Python 配置默认值，避免新环境重新回退到旧的 `320ms`。
- 在 `wake_word_node` 启动日志中打印 `trailing_silence_ms`，便于部署后快速确认参数生效。
- 补充本次调参的学习文档，解释 endpointing 与尾静音窗口的工程取舍。

## Impacted Files
- `.env`
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `docs/learning-wake-tail-silence-tuning.md`
