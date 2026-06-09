# Business Change Record

- Timestamp: 2026-06-08 00:40:25 +0800
- Feature/Module: wake-word-speaking-no-early-recovery

## Change Direction
- From: 唤醒节点在 SPEAKING 状态下如果播放门提前释放，可能在播报尚未真正结束时强制恢复拾音，导致机器人自己的后半段语音被识别成用户输入。
- To: SPEAKING 状态不再被唤醒节点强制抢跑恢复；录音恢复依赖正常状态转换和播放完成事件，避免话没说完就开始识别。

## Key Changes
- 移除 SPEAKING 状态 2 秒强制恢复分支。
- 保留 LISTENING/ENDPOINTING/ASR_RUNNING/THINKING 的长时间 stale recovery。
- 新增测试确保 SPEAKING 会一直阻塞录音，直到外部状态转换。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word_node.py`
