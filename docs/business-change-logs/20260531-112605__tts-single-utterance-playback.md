# Business Change Record

- Timestamp: 2026-05-31 11:26:05 +0800
- Feature/Module: tts-single-utterance-playback

## Change Direction
- From: 普通大模型回复在 llm_stream 路径下会发布多个 dialog_chunk，每个 chunk 都触发一次 Piper 合成和 aplay 播放，长回答容易在段落之间出现明显停顿。
- To: 默认关闭流式分段 TTS，llm_stream 仍等待最终回复，但普通回复只作为一个完整 TTS 请求合成和播放；需要低延迟分段播报时可显式开启 ASSISTANT_STREAMING_TTS_ENABLED=true。

## Key Changes
- 新增 ASSISTANT_STREAMING_TTS_ENABLED 配置项，默认 false。
- llm_router_node 仅在配置开启时发布 DialogChunkEnvelope，默认只发布最终 DialogReplyEnvelope。
- compose 和 .env.example 暴露开关，并添加配置读取测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `compose.yaml`
- `.env.example`
- `tests/test_clients_and_envelopes.py`
