# Business Change Record

- Timestamp: 2026-06-08 00:33:41 +0800
- Feature/Module: wake-word-pending-tts-short-recovery

## Change Direction
- From: 待播放 TTS 兜底窗口过长时，退出聊天后被丢弃的 TTS 请求可能让唤醒抑制持续过久；窗口过短时，正在播放的正常 TTS 可能被提前恢复。
- To: 未开始播放的排队 TTS 使用短兜底窗口快速释放唤醒；已开始播放的 TTS 使用按文本长度估算的播放兜底，优先等待正常 completed 事件，避免播放中提前恢复。

## Key Changes
- 将排队未播放 TTS 的唤醒抑制兜底缩短到约 2.5 秒。
- 播放状态 tts_task_started/tts_first_audio/playing 进入后使用更长的 active playback deadline。
- 终止当前播放但仍有排队 TTS 时，重置 playback_started 并进入短排队窗口。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
