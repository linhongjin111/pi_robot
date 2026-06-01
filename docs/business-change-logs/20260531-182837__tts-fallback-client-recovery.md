# Business Change Record

- Timestamp: 2026-05-31 18:28:37 +0800
- Feature/Module: tts-fallback-client-recovery

## Change Direction
- From: Qwen TTS失败回退Piper后，主TTS客户端可能被永久切到Piper；当Piper未运行时后续播报会持续Connection refused。
- To: TTS回退只作用于当前请求，主TTS客户端保持云端Qwen；同时启动Piper作为本地兜底服务。

## Key Changes
- 移除TTS回退路径中把主客户端永久替换为Piper的逻辑。
- 增加回归断言，验证主TTS客户端在回退后仍保持原始客户端。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `tests/test_tts_bridge_node.py`
