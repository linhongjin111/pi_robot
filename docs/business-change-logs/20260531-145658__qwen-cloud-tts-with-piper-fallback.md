# Business Change Record

- Timestamp: 2026-05-31 14:56:58 +0800
- Feature/Module: qwen-cloud-tts-with-piper-fallback

## Change Direction
- From: TTS 默认使用本地 Piper；云端 Qwen/CosyVoice 只能通过独立测试脚本验证，运行时没有统一 provider 选择和失败回退。
- To: TTS 默认使用 Qwen cosyvoice-v3-flash 云端 WebSocket 合成；若主 TTS 在出音频前失败，自动回退到本地 Piper，并继续复用连续播放管道。

## Key Changes
- 新增 QwenTtsClient，按 DashScope WebSocket run-task/continue-task/finish-task 协议输出 PCM 流。
- EndpointConfig、compose、.env、.env.example 增加 ASSISTANT_TTS_PROVIDER 和 QWEN_TTS_* 配置，默认 provider=qwen。
- tts_bridge_node 构建主 TTS client 和 Piper fallback client，并在主 TTS 出音频前失败时自动降级。
- 新增 Qwen TTS 协议测试和 TTS fallback 测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_tts_bridge_node.py`
- `compose.yaml`
- `.env`
- `.env.example`
