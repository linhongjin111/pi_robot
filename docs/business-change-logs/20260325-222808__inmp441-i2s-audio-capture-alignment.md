# Business Change Record

- Timestamp: 2026-03-25 22:28:08 +0800
- Feature/Module: inmp441 i2s audio capture alignment

## Change Direction
- From: 语音链路默认按 `16k / S16_LE / mono` 直接向 ALSA 读流，录放音设备也没有完全固定到树莓派的 I2S 声卡，导致 INMP441 这类 `48k / S32_LE / stereo slot` 麦克风在实际机器上容易采到全零或错误设备。
- To: 语音链路现在显式绑定到 `snd_rpi_googlevoicehat_soundcard`，录音按硬件原始格式采集后在应用层完成左声道提取和降采样，播放固定走 I2S 功放设备，唤醒词常驻监听和手动录音共用同一套转换逻辑。

## Key Changes
- 新增录音源格式配置，允许分别定义采集设备、播放设备、源采样率、源声道数、源采样格式和选用声道。
- `audio_io_node` 从原始 PCM 读取 `INMP441` 数据并转换成 `16k / mono` WAV，避免依赖 ALSA 的自动下采样。
- `wake_word_node` 改为按源格式持续读取窗口并在做 VAD 前统一转换，保证常驻唤醒监听与后续跟随录音使用一致输入。
- 更新 compose、README 和学习文档，明确树莓派 I2S 方案中“采集走 `hw`、播放走 `plughw`、格式转换放在应用层”的工程约束。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `docs/learning-i2s-alsa-device-binding.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/audio.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_io_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_audio_pipeline.py`
