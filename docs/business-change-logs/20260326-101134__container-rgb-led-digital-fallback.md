# Business Change Record

- Timestamp: 2026-03-26 10:11:34 +0800
- Feature/Module: container rgb led digital fallback

## Change Direction
- From: `set_led` 在容器内通过 `gpiozero.RGBLED` 初始化 RGB 灯，OpenClaw 能返回动作，但执行阶段会因 PWM 初始化失败而报错。
- To: `set_led` 改为三路数字 GPIO 控制，容器内收到 `red/green/blue` 动作后可以稳定点亮对应颜色并返回成功回执。

## Key Changes
- 将本地 RGB 灯适配器从 PWM 风格的 `RGBLED` 改为三个独立 `LED` 通道。
- 保持 `set_led` 动作协议不变，只调整底层 GPIO 落地方式，避免影响 OpenClaw 和状态机链路。
- 补充学习文档，记录为什么 Docker 内优先选择数字输出而不是 PWM。

## Impacted Files
- `docs/learning-rgb-led-container-gpio.md`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/skills.py`
