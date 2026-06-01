# Business Change Record

- Timestamp: 2026-05-31 17:05:48 +0800
- Feature/Module: led-pin-map-and-tts-pcm-playback-safety

## Change Direction
- From: 绿灯/蓝灯 GPIO 默认映射与实际接线相反；TTS 非流式 fallback 会把 audio/pcm 裸音频写成 .wav 并用普通 aplay 播放，Qwen 流式超时后可能产生巨大噪声。
- To: 绿灯默认映射为 GPIO22、蓝灯默认映射为 GPIO27；audio/pcm fallback 写为 .s16le 并使用 aplay raw S16_LE/22050Hz 播放，只有真正 WAV 才按 WAV 文件播放。

## Key Changes
- 修正 .env、.env.example、compose.yaml 和 EndpointConfig 的 green/blue LED GPIO 默认值。
- TTS fallback 根据 content_type 区分 raw PCM 与 WAV，raw PCM 不再伪装为 .wav。
- 新增 raw PCM fallback 回归测试，验证使用 aplay -t raw -f S16_LE -r 22050。

## Impacted Files
- `.env`
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `tests/test_tts_bridge_node.py`
