# Business Change Record

- Timestamp: 2026-06-07 22:29:21 +0800
- Feature/Module: focus-end-playback-and-flowmate-sync

## Change Direction
- From: 专注结束播报期间，上一段 TTS 完成或助手状态回到 IDLE 后，唤醒词节点可能提前恢复拾音；FlowMate 同步失败或缺配置时日志不够明确，演示时难以判断专注得分是否已发起 Web 上传。
- To: 专注结束及总结播报期间，唤醒词节点会持续抑制拾音直到排队 TTS 播放完成，并保留播放后 3 秒尾音抑制；FlowMate 在准备同步、成功、缺配置排队和失败排队时输出明确日志。

## Key Changes
- 唤醒词节点跟踪待播放 TTS 请求数量，避免多段语音排队时第一段完成就恢复 LISTENING。
- 助手状态回到 IDLE 时不再清空播放抑制，防止专注总结播报前的合成空窗被监听。
- 流式 TTS 的 tts_task_started、tts_first_audio、chunk_playing 状态纳入播放抑制。
- FlowMate 同步节点增加专注结束上传请求、成功和排队原因日志。
- 当前运行配置和示例默认播放后抑制窗口调整为 3000ms。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/playback_control.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/flowmate_sync_node.py`
- `tests/test_wake_word_node.py`
- `tests/test_playback_control.py`
- `tests/test_flowmate_sync_node.py`
- `.env`
- `.env.example`
- `compose.yaml`
