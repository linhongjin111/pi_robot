# Business Change Record

- Timestamp: 2026-05-31 11:09:24 +0800
- Feature/Module: qwen-cloud-asr-provider

## Change Direction
- From: 音频前端只支持本地 Whisper 流式 ASR；4 秒音频在树莓派 CPU 上使用 ggml-base 约需 20 秒，且容易误识别短控制指令。
- To: 音频前端支持通过 ASSISTANT_ASR_PROVIDER=qwen 切换到 Qwen3-ASR-Flash 云端 ASR；录音截断后调用 DashScope OpenAI-compatible Chat Completions 音频输入接口返回文本。

## Key Changes
- 新增 QwenAsrClient，按官方 input_audio + qwen3-asr-flash 接口提交 wav base64。
- EndpointConfig 增加 Qwen ASR endpoint、model、key、prompt、timeout 配置。
- audio_frontend_node 根据 ASSISTANT_ASR_PROVIDER 在本地 Whisper 和 Qwen ASR 之间切换。
- compose 和 .env 接入 Qwen ASR 运行参数。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_clients_and_envelopes.py`
- `compose.yaml`
- `.env`
