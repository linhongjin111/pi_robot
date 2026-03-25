# Business Change Record

- Timestamp: 2026-03-25 20:03:32 +0800
- Feature/Module: always-on wake word listener
- Summary: 新增基于持续录音、轻量VAD和Whisper短句识别的常驻唤醒词能力。

## Change Direction
- From: 系统只能通过手动录音服务或手工注入音频片段进入语音对话链路，不能常驻监听唤醒词。
- To: 系统新增常驻唤醒词监听节点，持续监听麦克风短句，命中唤醒词后将去掉唤醒词的文本直接送入对话链路。

## Key Changes
- 新增 wake_word_node，基于 arecord 常驻读取 ALSA 音频流。
- 新增短窗 VAD 分段和唤醒词前缀剥离逻辑。
- 状态机支持从 IDLE 直接接受唤醒词触发的 ASR 文本。
- 补充学习文档，解释实现方案、工程取舍和面试表述。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/launch/assistant.launch.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/audio.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/topics.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_manager_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_wake_word.py`
- `docs/learning-wake-word-always-on.md`
