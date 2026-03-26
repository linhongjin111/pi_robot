# Business Change Record

- Timestamp: 2026-03-26 11:00:42 +0800
- Feature/Module: pi4 i2s overlay runtime fix

## Change Direction
- From: `googlevoicehat-soundcard` overlay 在 Pi 4 上未生效，系统没有注册出 `sndrpigooglevoi` 声卡，导致麦克风常驻监听和功放播放都无法正常工作。
- To: 修正 Pi 4 的 I2S overlay 配置并重启后，系统已注册 `sndrpigooglevoi` 声卡，本地播放恢复，完整语音链路可完成到 `playback completed`。

## Key Changes
- 修正树莓派系统层 `config.txt` 中 `googlevoicehat-soundcard` 的生效范围，使其对 Pi 4 生效。
- 重启后确认 `sndrpigooglevoi` 声卡出现在 ALSA 设备列表中。
- 重新验证 `audio_segment -> whisper_local -> OpenClaw -> GPIO -> Piper -> aplay` 完整链路，确认播放成功完成。

## Impacted Files
- `/boot/firmware/config.txt`
- `docs/learning-pi4-i2s-overlay-fix.md`
