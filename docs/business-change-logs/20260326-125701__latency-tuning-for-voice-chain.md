# Business Change Log

- Timestamp: 2026-03-26 12:57:01
- Feature: voice-chain latency tuning

## From

语音链路在树莓派上存在明显等待感：

- 唤醒后尾静音等待偏长
- 本地 Whisper 推理耗时高
- OpenClaw 在收到内容后还会继续等待
- 动作类请求返回经常带自然语言解释，结构化动作稳定性不足

## To

语音链路调整为更偏实时的策略：

- 本地 ASR 默认使用更轻量的实时参数
- OpenClaw 客户端减少尾部等待时间
- 发往 OpenClaw 的内容改为紧凑结构化动作规划提示
- 动作类请求优先返回可执行 JSON，减少冗长回复

## Key Changes

- Whisper 默认线程数提高到 3，并改为更偏实时的 server 参数
- OpenClaw 客户端新增可配置的 `timeout` 和 `idle after content` 窗口
- 默认唤醒尾静音时间从 `1500ms` 收短到 `1200ms`
- OpenClaw bridge 改为发送结构化动作规划提示，稳定 `reply_text + actions` 输出
- 增加对应配置与测试

## Impacted Files

- `compose.yaml`
- `.env.example`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/openclaw_bridge_node.py`
- `tests/test_clients_and_envelopes.py`
- `docs/learning-latency-tuning-on-pi.md`

## Summary

这次变更把“慢”和“动作不稳定”一起处理了。目标不是极限跑分，而是让 Pi 4 上的语音控制更接近可交互的端侧终端体验。
