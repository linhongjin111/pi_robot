# Business Change Record

- Timestamp: 2026-05-31 19:24:00 +0800
- Feature/Module: voice-endpointing-trailing-silence

## Change Direction
- From: 唤醒后语音采集在检测到约1000ms静音后结束录音。
- To: 唤醒后语音采集在检测到约1500ms静音后结束录音，减少短暂停顿导致的提前截断。

## Key Changes
- 将ASSISTANT_WAKE_WORD_TRAILING_SILENCE_MS从1000调整为1500。
- 重启piper_local和ros2_app，使新参数生效。

## Impacted Files
- `.env`
