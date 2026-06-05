# Business Change Record

- Timestamp: 2026-06-04 22:21:52 +0800
- Feature/Module: oled-listening-expression-recovery

## Change Direction
- From: OLED 表情节点在任意 TTS 播放完成后都会回到 neutral，导致唤醒确认音结束后覆盖正在倾听的表情。
- To: OLED 表情节点在播放完成后恢复到当前 assistant state 对应表情，LISTENING 状态会继续显示倾听表情，唤醒惊讶表情只短暂覆盖。

## Key Changes
- FaceExpressionRuntime 保存当前 assistant_state，并在 playback completed 时恢复对应基础表情。
- wake event 改为 800ms 短暂 surprised 覆盖，避免长期遮住 listening。
- 新增回归测试覆盖 listening 状态下播放完成后的表情恢复。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/face_expression.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/expression_display_node.py`
- `tests/test_expression_display.py`
