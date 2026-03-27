# Business Change Log

- Timestamp: `2026-03-27 20:05:35`
- Feature/Module: `streaming asr input path`

## From

- 统一节点虽然会在采集窗口里尝试发送流式音频，但最终仍可能回退到整段 WAV 的 `transcribe_file` 识别。
- 流式 ASR 的窗口发送、partial/final 收集和最终收口分散在节点方法里。

## To

- 统一节点默认要求 `Whisper WS /ws` 流式链路可用，采集窗口内直接发送 pre-roll 和实时帧，流式结果作为主识别结果返回。
- 流式 ASR 会话被抽成独立模块，统一处理打开连接、轮询 partial、收取 final 和结束超时。

## Key Changes

- 新增 `StreamingAsrSession`，封装流式 ASR 生命周期。
- 统一节点会话采集路径改成只依赖流式 ASR 会话，不再把 `transcribe_file` 作为默认主路径。
- 新增配置项 `ASSISTANT_ASR_REQUIRE_STREAMING`，默认开启。
- 补充流式 ASR 会话单元测试，覆盖 partial/final 聚合和强制流式失败场景。

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/live_asr.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_live_asr.py`
- `.env.example`
- `compose.yaml`
- `README.md`

## Summary

- 第三阶段完成后，输入侧识别链路已经默认进入“先流式、后收口”的模式，下一阶段只需要在这条常驻采集链路上补打断和防自激。
