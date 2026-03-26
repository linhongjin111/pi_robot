# Business Change Log

- Timestamp: 2026-03-26 13:05:54
- Feature: split chat and action routing

## From

所有用户文本都按“本地动作规划”路径发往 OpenClaw。

结果是：

- 动作控制较稳定
- 但普通聊天回复风格过于工具化
- 普通聊天在短收尾窗口下可能被截断

## To

用户请求改为先做轻量路由：

- 本地动作请求走结构化动作规划提示
- 普通聊天走自然语言对话路径
- 两类请求使用不同的收尾等待窗口

## Key Changes

- 新增本地动作请求关键词路由
- 普通聊天不再强制套用动作规划器提示
- `OpenClawGatewayClient.send_chat()` 支持按请求覆盖 `idle_after_content_ms`
- 动作请求继续保持结构化 JSON 输出约束
- 普通聊天使用更长的收尾窗口，避免回复截断

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
- `docs/learning-chat-and-action-routing.md`

## Summary

这次变更把“自由聊天”和“设备动作控制”从同一条提示链路中拆开，恢复自然对话体验，同时保留设备动作的稳定性。
