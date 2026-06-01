# Business Change Record

- Timestamp: 2026-05-31 19:56:35 +0800
- Feature/Module: streaming-tool-speech-dedup

## Change Direction
- From: 流式 LLM 回复已经播放后，如果最终回复包含工具调用，工具成功执行后还会再次播放完整回复，导致用户听到重复语音或工具确认覆盖自然回答。
- To: 流式 LLM 回复已经播放后，工具成功执行只发空 final chunk 收尾，不再重复播放完整回复；工具失败仍播报失败提示。

## Key Changes
- 在 SessionOrchestratorNode 中为流式工具会话记录成功回复抑制标记。
- 工具成功返回时发送空 final chunk 保持 TTS 播放队列和状态机收尾，避免重复播报。
- 增加节点级测试覆盖流式文本、toolcall、action result 的重复播报场景。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_session_orchestrator_node.py`
