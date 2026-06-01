# Business Change Record

- Timestamp: 2026-05-31 22:17:04 +0800
- Feature/Module: tracking-stop-intent-precedence

## Change Direction
- From: 停止看着我、不要看着我、别看着我等说法没有命中停止跟踪意图，会因为包含看着我而误触发 start_tracking。
- To: 跟踪意图先判断停止/取消/不要/别等否定词和跟踪目标组合，停止看着我等说法会稳定调用 stop_tracking。

## Key Changes
- 将 tracking 停止意图改为否定词 + 跟踪目标组合判断。
- 增加停止看着我的本地意图测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `tests/test_focus_feature.py`
