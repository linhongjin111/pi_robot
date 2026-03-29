# Business Change Record

- Timestamp: 2026-03-27 16:24:22 +0800
- Feature/Module: fully streaming voice chain

## Change Direction
- From: 统一节点已经做到实时端点采集和 OpenClaw 增量文本回复，但 ASR 仍以整段音频文件结束后再识别，TTS 仍以整句合成 wav 后再播放。
- To: 统一节点默认链路升级为 Whisper websocket 持续送 PCM、结束即拿 final，OpenClaw 继续增量文本消费，Piper websocket 原始 PCM 边到边播；HTTP 批量接口仅保留为兼容回退。

## Key Changes
- 恢复并统一 core/clients.py 的 OpenClaw websocket、Whisper 流式会话和 Piper 流式合成客户端实现。
- 新增 whisper_local 包装服务，对外暴露 POST /inference 与 WS /ws，并在容器内常驻 whisper-server 热模型。
- 新增 piper_local 包装服务，对外暴露 POST / 与 WS /ws，并在容器内常驻加载 PiperVoice。
- voice_terminal_node 的手动录音与唤醒后跟随录音改为采集窗口内持续送 ASR；播放路径改为优先消费 Piper 原始 PCM 流并直接写入 aplay stdin。
- 补齐配置、文档与测试，使默认环境变量、说明文档和单测全部对齐 OpenClaw/Whisper/Piper 的流式链路。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `docker/piper_local/Dockerfile`
- `docker/piper_local/piper_server.py`
- `docker/whisper_local/Dockerfile`
- `docker/whisper_local/whisper_server.py`
- `docs/architecture.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_clients_and_envelopes.py`
