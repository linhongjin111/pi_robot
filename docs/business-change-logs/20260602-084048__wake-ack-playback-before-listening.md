# Business Change Record

- Timestamp: 2026-06-02 08:40:48 +0800
- Feature/Module: wake-ack-playback-before-listening

## Change Direction
- From: 唤醒确认语等待使用较短的文本长度估算，可能在确认语真实播放完成前开始采集，导致麦克风录到助手自己的确认语。
- To: 唤醒确认语播放会等待真实 playback terminal state，并在开始采集前留出短暂音频 drain 间隔，降低确认语被录入 ASR 的风险。

## Key Changes
- Audio Frontend 的 wake acknowledgement TTS 透传 conversation_id/turn_index。
- 将确认语等待从短文本估算改为基于预置 WAV 时长或保守最小 2.5 秒的等待，并要求 playback_state 事件释放 waiter。
- 播放完成后额外等待 250ms 再开始采集，避免扬声器尾音进入麦克风。
- 新增音频前端单元测试覆盖确认语上下文透传和等待时长下限。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `tests/test_audio_frontend_node.py`
