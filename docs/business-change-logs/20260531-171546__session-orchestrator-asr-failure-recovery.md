# Business Change Record

- Timestamp: 2026-05-31 17:15:46 +0800
- Feature/Module: session-orchestrator-asr-failure-recovery

## Change Direction
- From: 录音或ASR在未发布audio_segment时失败，会话状态可能停在LISTENING，后续唤醒词被编排器忽略。
- To: 收到ASR结果时会补齐END_OF_SPEECH和START_ASR状态推进，错误提示播放完成后会话回到IDLE并可再次唤醒。

## Key Changes
- 在会话编排节点收到ASR文本前补齐缺失的端点检测和ASR运行状态。
- 增加节点级回归测试，覆盖ASR错误从LISTENING恢复到SPEAKING并在播放完成后回到IDLE。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_session_orchestrator_node.py`
