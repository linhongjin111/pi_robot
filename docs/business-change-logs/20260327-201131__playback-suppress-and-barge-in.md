# Business Change Log

- Timestamp: `2026-03-27 20:11:31`
- Feature/Module: `playback suppress / barge-in`

## From

- 播放期的抑制逻辑会直接挡住唤醒监听，系统在播报时无法通过唤醒词打断当前回复。
- 播放状态更新和唤醒抑制逻辑散落在节点里，`interrupted` 场景没有单独处理。

## To

- 播放期仍默认抑制普通唤醒误触发，但在开启 `barge-in` 时，用户可以在播报中再次说出唤醒词来打断当前播报并切回新会话。
- 播放状态、抑制窗口和 barge-in 例外逻辑统一收敛到独立控制模块，`interrupted` 不再额外延长抑制窗口。

## Key Changes

- 新增播放控制模块，统一管理播放抑制和 barge-in 例外逻辑。
- 唤醒监听在 barge-in 模式下允许在播放期间继续保留唤醒词检测。
- 播放被人工或 barge-in 中断时，统一节点会显式发布 `interrupted` 播放状态并驱动状态机进入 `INTERRUPT` 分支。
- 会话采集路径和唤醒监听路径解耦，播放抑制不再阻塞新的会话采集。
- 补充播放控制单元测试，覆盖播放期抑制、barge-in 放行和 `interrupted` 状态。

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/playback_control.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_playback_control.py`
- `.env.example`
- `compose.yaml`
- `README.md`

## Summary

- 四个阶段完成后，当前统一节点已经具备独立 KWS、WebRTC VAD + 降噪、默认全流式 ASR，以及播放期唤醒打断能力。
