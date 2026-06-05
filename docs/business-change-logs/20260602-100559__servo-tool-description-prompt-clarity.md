# Business Change Record

- Timestamp: 2026-06-02 10:05:59 +0800
- Feature/Module: servo-tool-description-prompt-clarity

## Change Direction
- From: servo_nod 和 servo_shake 的 function tool 描述包含 yes-style/no-style answers，容易诱导模型把点头摇头当作回答语义而不是附加物理动作。
- To: servo_nod 和 servo_shake 的 function tool 描述只保留明确的物理动作用途，不再把 yes/no 风格回答映射为工具调用。

## Key Changes
- 移除 servo_shake 描述中的 no-style answers。
- 移除 servo_nod 描述中的 yes-style answers，并改为 explicit nodding requests。
- 增加能力注册表测试，防止 function tool 描述再次包含 yes-style/no-style。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `tests/test_architecture_layers.py`
