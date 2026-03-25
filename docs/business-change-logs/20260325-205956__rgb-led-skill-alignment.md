# Business Change Record

- Timestamp: 2026-03-25 20:59:56 +0800
- Feature/Module: rgb-led skill alignment

## Change Direction
- From: set_led 按单色 LED 建模，只控制 GPIO17，和学科实践里的 RGB LED 接线不一致。
- To: set_led 现在按 RGB LED 建模，默认控制 GPIO17/GPIO27/GPIO22，并支持可选 color 参数驱动红绿蓝三色。

## Key Changes
- 新增 RGB 引脚和默认颜色配置，默认值对齐学科实践四实验一的 RGB 作业接线。
- LocalActionExecutor 从单色 LED 执行器改为 RGB LED 执行器，并兼容 on 布尔参数加可选 color 字段。
- 更新 OpenClaw skill 说明、README 手工测试命令和学习文档，补充 RGB 颜色校验测试。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `docs/architecture.md`
- `docs/learning-gpio-led-skill.md`
- `docs/learning-rgb-led-skill.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/contracts.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/skills.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/action_executor_node.py`
- `skills/robot-control/SKILL.md`
- `tests/test_contracts_and_state_machine.py`
- `tests/test_local_action_executor.py`
