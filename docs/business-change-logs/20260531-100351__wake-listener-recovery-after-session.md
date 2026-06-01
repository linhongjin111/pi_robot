# Business Change Record

- Timestamp: 2026-05-31 10:03:51 +0800
- Feature/Module: wake-listener-recovery-after-session

## Change Direction
- From: 唤醒节点收到会话结束后的 IDLE 状态时没有主动清理播放抑制和检测器状态；若错过 IDLE 或内部状态停留在忙碌态，进程可能存活但不重新打开麦克风监听。
- To: 唤醒节点收到 IDLE 后立即清理播放/噪声抑制和检测器状态；忙碌态超时后自动恢复到 IDLE，确保会话结束后重新进入麦克风监听。

## Key Changes
- IDLE 状态处理时重置 handoff、playback、noise suppression 和 KWS detector。
- 增加 stale busy-state recovery，避免 wake listener 永久卡在非监听状态。
- 补充单元测试验证 IDLE 会清理阻塞运行标志。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word.py`
