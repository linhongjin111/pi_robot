# Business Change Record

- Timestamp: 2026-06-07 22:16:02 +0800
- Feature/Module: focus-mode-exits-continuous-conversation

## Change Direction
- From: 开启专注模式后，语音回复播放完成仍会进入连续对话 followup listening，设备继续保持听取用户后续话语。
- To: 当本轮工具调用包含 start_focus_session 时，系统标记本轮播放后关闭对话；回复播报完成后回到 IDLE，不再发布 continuous_followup 采音请求。

## Key Changes
- SessionOrchestratorNode 在处理 DialogReplyEnvelope actions 时识别 start_focus_session。
- 复用 close_after_playback 机制，保证专注模式启动播报完成后结束当前连续对话。
- 新增回归测试覆盖开始专注后不再触发连续 followup 采音。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_session_orchestrator_node.py`
