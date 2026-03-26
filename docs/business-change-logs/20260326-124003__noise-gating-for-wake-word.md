# Business Change Record

- Timestamp: 2026-03-26 12:40:03 +0800
- Feature/Module: noise gating for wake word
- Summary: 针对环境噪声被误分段并转写成伪文本的问题，提升本地唤醒前端的抗噪能力，避免常驻监听在噪声环境里反复空转。

## Change Direction
- From: 常驻唤醒链路仅依赖较低的 RMS 分段阈值，环境噪声也可能切成候选音频，再被本地 ASR 误识别成 `(字幕:J Chong)`、`(拍攝)` 这类伪文本，导致系统频繁空转。
- To: VAD 阈值小幅上调，同时对明显非语音转写文本做直接判废，并在噪声命中后增加短冷却窗口，减少环境噪声场景下的重复切段和无效转写。

## Key Changes
- 将 `VAD_RMS_THRESHOLD` 默认值从 `450` 提高到 `500`。
- 新增 `ASSISTANT_WAKE_WORD_NOISE_COOLDOWN_MS`，用于噪声误识别后的短抑制窗口。
- 新增 `looks_like_non_speech_text()`，过滤括号字幕型文本和明显非口语关键词。
- `wake_word_node` 在非语音噪声文本出现后记录 `wake_candidate_noise` 并启动冷却，而不是继续高频空转。

## Impacted Files
- `.env` (local runtime config)
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word.py`
- `docs/learning-noise-gating-for-wake-word.md`
