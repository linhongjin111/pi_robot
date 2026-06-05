# Business Change Record

- Timestamp: 2026-06-02 08:15:51 +0800
- Feature/Module: continuous-conversation-playback-gating

## Change Direction
- From: 连续对话 follow-up 可能响应同一 session 的任意 completed 播放状态，包括唤醒确认语或非最终播放事件，导致系统在用户输入前自动进入下一轮监听。
- To: 连续对话 follow-up 只会在助手最终回复 TTS 播放完成后触发；唤醒确认语完成不会启动下一轮，也不会提前改变当前 LISTENING 状态。

## Key Changes
- Session Orchestrator 增加 followup-after-playback 门闩，只在发布最终助手回复 TTS 时允许播放完成触发 follow-up。
- 播放状态处理忽略非最终回复播放完成事件，避免唤醒确认语导致自循环。
- 新增回归测试覆盖 wake ack completed 不触发 continuous_followup。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_session_orchestrator_node.py`
