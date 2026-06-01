# Business Change Record

- Timestamp: 2026-05-31 17:27:31 +0800
- Feature/Module: multi-action-local-intent

## Change Direction
- From: 本地意图解析命中灯光或舵机等简单设备动作后会立即返回，同一句命令只能产生一个工具动作。
- To: 本地意图解析会收集同一句中的多个简单设备动作，并按语句顺序生成多个工具动作交给执行层逐个执行。

## Key Changes
- 将音量、灯光、舵机简单动作先收集再判断，支持一个语音命令生成多个SkillAction。
- 增加灯光加舵机组合命令测试，并验证动作顺序保留。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `tests/test_focus_feature.py`
