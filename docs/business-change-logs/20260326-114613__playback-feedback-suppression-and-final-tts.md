# Business Change Record

- Timestamp: 2026-03-26 11:46:13 +0800
- Feature/Module: playback feedback suppression and final tts
- Summary: 为常驻唤醒链路增加播报期间抑制与播报后冷却，防止设备把自己的播报重新当成唤醒词；同时将 TTS 输入收敛为清洗后的最终回复文本，不再直接播报思考或中间流式内容。

## Change Direction
- From: 播报期间常驻唤醒仍在工作，音箱内容会被麦克风重新收进来，再被文本唤醒层误判成新一轮指令；OpenClaw 桥接层也会把原始流式 assistant 文本直接拼成 `reply_text`，导致思考/中间文本可能进入 TTS。
- To: 播报开始后常驻唤醒自动进入抑制状态，播报完成后继续保留短冷却窗口；进入 TTS 之前会先清洗原始回复文本，只保留结构化 `reply_text` 或最终回答内容。

## Key Changes
- 新增 `ASSISTANT_WAKE_WORD_PLAYBACK_SUPPRESS_MS` 配置，控制播报期间及播报后的唤醒抑制窗口。
- `wake_word_node` 在 `TTS request` 阶段就提前进入抑制，并在 `synthesized/playing/completed/failed` 阶段持续更新抑制状态。
- 唤醒词匹配逻辑忽略过短别名，减少两字近音词带来的误触发风险。
- OpenClaw 桥接层新增可播报文本清洗逻辑，优先保留结构化 `reply_text` 并过滤 `<think>`、`最终回答` 前缀及常见思考行。

## Impacted Files
- `.env` (local runtime config)
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_wake_word.py`
- `docs/learning-playback-feedback-and-final-tts.md`
