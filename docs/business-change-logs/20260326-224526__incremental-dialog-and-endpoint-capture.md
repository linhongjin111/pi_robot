# Business Change Log

- Timestamp: 2026-03-26 22:45:26
- Feature: incremental dialog and endpoint capture

## From

统一节点已经完成单节点收敛，但默认链路里仍有两个明显的“整段等待”点：

- 普通聊天必须等待 `OpenClaw` 完整返回后才开始 TTS
- `/assistant/capture_audio` 仍按固定时长录音，再做后处理

这样会让用户感受到“说完后还要等一段才开口”。

## To

默认普通聊天路径改为增量输出：

- `OpenClaw` 文本流边到边消费
- 回复按句子切块后立即送 `Piper` 合成与播放
- 手动录音入口改为实时端点式采集，说完后自动收口

## Key Changes

- `OpenClawGatewayClient` 新增流式事件输出，暴露 assistant 文本增量和最终结果
- 新增回复切块器，抑制结构化 JSON 输出的误播报
- `voice_terminal_node` 普通聊天路径改为边收边播
- `voice_terminal_node` 的 `/assistant/capture_audio` 改为实时端点采集，不再固定等待整段录音完成
- 新增流式相关测试，覆盖增量文本与文本切块逻辑

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/streaming.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_streaming.py`
- `README.md`
- `docs/architecture.md`

## Summary

这次变更把“统一节点但仍整段等待”的普通聊天路径进一步改成了增量回复路径。现在设备在聊天场景下不再等完整回复落地后才开口，而是能按句子边收到、边合成、边播放。
