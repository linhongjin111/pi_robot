# Business Change Record

- Timestamp: 2026-05-31 15:19:00 +0800
- Feature/Module: local-prebuilt-wake-ack-audio

## Change Direction
- From: 每次唤醒确认音都走 TTS 请求，默认 Qwen 云端时会产生额外网络延迟，网络波动时还会影响唤醒后的录音节奏。
- To: 唤醒确认音预先生成为本地女声 WAV；唤醒时 TTS 请求携带 audio_path，tts_bridge_node 直接播放本地文件，普通回复仍默认使用 Qwen TTS。

## Key Changes
- 新增 wake_ack_longanhuan.wav，本地缓存“我在，请讲”女声确认音。
- TtsRequestEnvelope 增加 audio_path，tts_bridge_node 支持直接播放预生成 WAV。
- audio_frontend_node 在 wake ack 请求中传入 ASSISTANT_WAKE_ACK_AUDIO_PATH。
- 默认 Qwen TTS 音色改为 longanhuan 女声。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/assets/wake_ack_longanhuan.wav`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `tests/test_tts_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
- `compose.yaml`
- `.env`
- `.env.example`
