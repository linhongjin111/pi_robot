# Business Change Record

- Timestamp: 2026-06-08 00:21:57 +0800
- Feature/Module: wake-word-recovery-after-chat-exit

## Change Direction
- From: 退出聊天或打断播报时，部分已进入 TTS 队列的请求可能被丢弃且没有播放完成事件，唤醒节点的待播放计数无法归零，导致后续唤醒长期被抑制。
- To: 唤醒节点为待播放 TTS 增加超时兜底，IDLE 状态下未开始播放的 TTS 会短时间后释放；SPEAKING 状态如果播放门已释放也会自动恢复到 IDLE，避免退出聊天后无法再唤醒。

## Key Changes
- 为待播放 TTS 增加 deadline 和 stale recovery，避免丢弃请求造成播放门永久占用。
- IDLE 状态下未开始播放的 TTS 使用短兜底窗口，兼顾专注总结排队防自监听和正常交互恢复。
- SPEAKING 状态在无播放占用时自动恢复，防止状态卡死阻塞唤醒。
- 新增唤醒节点回归测试覆盖聊天退出后 stale pending TTS 释放。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word_node.py`
