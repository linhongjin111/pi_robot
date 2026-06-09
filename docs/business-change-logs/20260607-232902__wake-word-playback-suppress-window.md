# Business Change Record

- Timestamp: 2026-06-07 23:29:02 +0800
- Feature/Module: wake-word-playback-suppress-window

## Change Direction
- From: 播放后唤醒抑制窗口配置为 3000ms，播报结束后交互恢复更保守，但会降低连续交互速度。
- To: 播放后唤醒抑制窗口配置回 800ms，保留排队 TTS 播放占用修复，同时减少播报结束后的等待时间。

## Key Changes
- 将 ASSISTANT_WAKE_WORD_PLAYBACK_SUPPRESS_MS 从 3000 调回 800。
- 同步更新当前 .env、示例配置和 Compose 默认值。

## Impacted Files
- `.env`
- `.env.example`
- `compose.yaml`
