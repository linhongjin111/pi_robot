# Business Change Record

- Timestamp: 2026-03-27 16:08:13 +0800
- Feature/Module: grok2api gateway integration
- Summary: Replace the OpenClaw chat gateway dependency with a grok2api-backed client.

## Change Direction
- From: 语音终端通过 OpenClaw Gateway WebSocket 协议发起对话请求，本仓库 Compose 和示例配置默认围绕本地 OpenClaw 容器组织。
- To: 语音终端改为直接调用本机 grok2api 提供的 OpenAI 兼容 HTTP/SSE 接口，Compose、示例配置和文档默认围绕外部 grok2api 服务组织。

## Key Changes
- 将 OpenClawGatewayClient 底层传输改为 grok2api /v1/chat/completions，并保留 send_chat/stream_chat 调用面。
- 新增 GROK2API_BASE_URL、GROK2API_API_KEY、GROK2API_MODEL 等配置，并保留旧 OPENCLAW 超时参数兼容回退。
- 更新 Compose、示例环境变量、本地 .env 和 README，使默认运行路径不再依赖仓库内 openclaw_gateway 服务。
- 重写客户端单测，覆盖 grok2api 的同步响应、SSE 流式增量和配置解析。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `compose.yaml`
- `.env.example`
- `.env`
- `README.md`
- `tests/test_clients_and_envelopes.py`
