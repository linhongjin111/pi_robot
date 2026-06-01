# Business Change Record

- Timestamp: 2026-05-31 09:00:13 +0800
- Feature/Module: grok2api-dialog-request

## Change Direction
- From: HTTP 对话请求固定携带 reasoning_effort=none，部分 OpenAI-compatible 后端会拒绝该枚举值，系统随后播报网络暂时不可用。
- To: HTTP 对话请求默认不携带 reasoning_effort；只有显式设置 GROK2API_REASONING_EFFORT 时才传递该字段。

## Key Changes
- 移除 grok2api HTTP payload 中的 reasoning_effort=none 硬编码。
- 新增测试覆盖默认不传 reasoning_effort，以及环境变量覆盖为 low 的情况。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `tests/test_clients_and_envelopes.py`
