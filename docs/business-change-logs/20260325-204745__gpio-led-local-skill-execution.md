# Business Change Record

- Timestamp: 2026-03-25 20:47:45 +0800
- Feature/Module: gpio-led local skill execution

## Change Direction
- From: set_led 只是占位动作，OpenClaw 即使返回开灯指令，系统也不会真的控制树莓派 GPIO。
- To: set_led 现在会通过 gpiozero 在树莓派上真实控制 GPIO17 默认 LED，并在节点退出时清理 GPIO 资源。

## Key Changes
- 新增 ASSISTANT_LED_GPIO_PIN 和 ASSISTANT_LED_ACTIVE_HIGH 配置，并传入 action_executor_node 本地执行器。
- LocalActionExecutor 懒加载并复用 gpiozero.LED 设备，执行 set_led 时真实开关灯。
- 补充 LED 技能测试、学习文档和 README 手工测试说明。

## Impacted Files
- `.env.example`
- `README.md`
- `compose.yaml`
- `docker/ros2_app/Dockerfile`
- `pyproject.toml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/skills.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/action_executor_node.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_local_action_executor.py`
- `docs/learning-gpio-led-skill.md`
