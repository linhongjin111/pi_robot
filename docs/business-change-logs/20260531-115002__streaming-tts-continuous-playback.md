# Business Change Record

- Timestamp: 2026-05-31 11:50:02 +0800
- Feature/Module: streaming-tts-continuous-playback

## Change Direction
- From: 流式回复要么默认关闭分段播报以避免断续，要么每个 TTS chunk 独立启动 Piper/aplay，容易在段与段之间产生空隙。
- To: 默认开启 LLM 分句 TTS；TTS 桥对同一会话复用一个连续 aplay 进程，并用后台 writer 队列持续写入 Piper 输出的 PCM，最终 chunk 到来后再关闭播放器。

## Key Changes
- ASSISTANT_STREAMING_TTS_ENABLED 默认改为 true，并写入 compose/.env/.env.example。
- tts_bridge_node 新增连续播放状态、音频队列和 writer 线程，同一 session 的多个 TTS chunk 只启动一次 aplay。
- 补充测试验证多个 chunk 复用同一个播放器并在最终 chunk 后关闭。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `tests/test_tts_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
- `compose.yaml`
- `.env`
- `.env.example`
