# Business Change Record

- Timestamp: 2026-03-25 20:36:00 +0800
- Feature/Module: wake-word followup session capture
- Summary: 将常驻唤醒词升级为两阶段交互：先唤醒，再持续监听后续完整命令。

## Change Direction
- From: 系统命中唤醒词后，只能处理同一句里已经包含的短命令，不能在唤醒后继续监听下一句完整指令。
- To: 系统命中唤醒词后，会继续使用同一麦克风流监听后续整句，直到检测到说话结束，再把完整文本送入 OpenClaw 和 TTS 主链路。

## Key Changes
- wake_word_node 现在在同一音频流中完成唤醒检测和后续整句采集，避免多进程抢占麦克风。
- 新增唤醒词文本分类逻辑，区分纯唤醒、唤醒词+同句命令、未命中三种情况。
- 补充 followup 超时配置、学习文档和单元测试。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word.py`
- `docs/learning-wake-followup-session.md`
