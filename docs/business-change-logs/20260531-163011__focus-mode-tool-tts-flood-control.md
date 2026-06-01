# Business Change Record

- Timestamp: 2026-05-31 16:30:11 +0800
- Feature/Module: focus-mode-tool-tts-flood-control

## Change Direction
- From: 专注模式启动后，focus_guardian_node 会在高频视觉跟踪状态回调中重复发布 LED 工具调用；这些内部工具结果会被 session_orchestrator_node 当成用户会话工具结果并默认播报“好的。”，可能造成工具调用和 TTS 队列洪泛。
- To: 专注模式内部工具结果带 source 并被会话编排器忽略；focus_guardian_node 只在 LED 颜色变化时发布 set_led 工具调用，避免视觉跟踪期间重复触发工具结果和 TTS 播报。

## Key Changes
- ActionResultEnvelope 增加 source 字段，ToolHubNode 透传 ToolCallEnvelope.source。
- SessionOrchestratorNode 忽略非 session_orchestrator 来源的工具结果，避免内部 LED 操作触发默认语音回复。
- FocusGuardianNode 对 LED 颜色进行去重，颜色不变时不重复发布 set_led。
- 新增测试覆盖专注 LED 去重和 action result source round-trip。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tool_hub_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_guardian_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`
- `tests/test_focus_feature.py`
- `tests/test_clients_and_envelopes.py`
