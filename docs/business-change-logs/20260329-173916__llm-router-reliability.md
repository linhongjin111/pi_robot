# Business Change Record

- Timestamp: 2026-03-29 17:39:16 +0800
- Feature/Module: llm-router-reliability
- Summary: Add resilient provider routing and unified connector errors.

## Change Direction
- From: LLM Router 只有单 connector 直连和本地 fallback；缺少 provider 选择、重试、熔断以及统一错误语义，运行时也无法观察 fallback 原因。
- To: LLM Router 现在支持 provider 顺序、重试、熔断、统一 connector 错误码和 fallback reason；对话结果会带上 provider 和 fallback 诊断信息。

## Key Changes
- 新增 connector 错误模型和兼容包装，支持旧 connector 和新 connector API 并存。
- LLMRouter 增加 retry、circuit breaker、provider order 和 fallback reason。
- OpenClawWsConnector 统一把 timeout/auth/rate-limit/unavailable 等错误映射为标准 connector error。
- llm_router_node 和 dialog_reply 指标增加 provider/fallback 诊断字段。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/base.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openclaw_ws.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/llm_router.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`
- `tests/test_architecture_layers.py`
