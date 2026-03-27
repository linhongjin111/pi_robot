# Business Change Record

- Timestamp: 2026-03-27 21:31:48 +0800
- Feature/Module: streaming-voice-runtime-stability

## Change Direction
- From: 本地 Whisper/Piper 服务虽然已经接入流式链路，但 whisper_local 和 piper_local 缺少 WebSocket 运行时，/ws 返回 404；Piper HTTP 合成在 piper-tts 1.4.1 上直接报错；流式 ASR 在树莓派上会因中途 partial 推理和 end 阶段重复全量推理而超时，导致说话后没有响应。
- To: 本地 Whisper/Piper 服务已具备可用的 HTTP 和 WebSocket 运行时；Piper 兼容 piper-tts 1.4.1；流式 ASR 改为默认只在 end 时做一次最终识别，并按真实音频时长计算 finalize 等待窗口，流式链路可稳定返回最终文本，不再在 finish 阶段超时。

## Key Changes
- 为 whisper_local 和 piper_local 镜像补齐 FastAPI/Uvicorn/WebSocket 运行时依赖。
- 新增 Piper 兼容服务层，兼容 piper-tts 1.4.1 的 synthesize 接口和 PCM chunk 结构。
- 修复 whisper_local 流式 end 阶段的重复整段推理，并默认关闭中途 partial 推理，避免树莓派 CPU 上的双重延迟。
- 流式 ASR finalize 超时改为按实际音频长度估算，降低本地慢速 ASR 导致的误超时。

## Impacted Files
- `docker/piper_local/Dockerfile`
- `docker/piper_local/piper_server.py`
- `docker/whisper_local/Dockerfile`
- `docker/whisper_local/whisper_server.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/live_asr.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
