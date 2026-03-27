# Business Change Log

- Timestamp: `2026-03-27 20:00:16`
- Feature/Module: `audio frontend / vad`

## From

- 候选段切分和会话期端点都依赖 RMS 阈值判断。
- 输入窗口在送唤醒判断和 ASR 前没有独立的降噪处理。
- 默认帧长是 `32ms`，与 WebRTC VAD 的常用帧长不一致。

## To

- 候选段切分和会话期端点默认改为 `WebRTC VAD`，只在运行环境缺少依赖时回退到能量门限。
- 输入窗口统一改成 `20ms` 帧，并在 VAD 前先经过本地频谱降噪。
- 统一节点会在运行状态和启动日志中暴露实际生效的 `vad_engine`。

## Key Changes

- 新增音频前处理模块，提供本地频谱降噪。
- 新增 VAD 抽象和 WebRTC/能量双实现，统一通过工厂选择实际引擎。
- 统一节点把窗口送入 `audio_frontend -> vad -> segment capture` 热路径。
- 更新配置、依赖和文档，补齐前处理/VAD 单元测试。

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/audio_frontend.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/vad.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_vad_frontend.py`
- `pyproject.toml`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `docker/ros2_app/Dockerfile`
- `.env.example`
- `compose.yaml`
- `README.md`

## Summary

- 第二阶段完成后，唤醒候选切分和会话收口不再只靠音量阈值，后续阶段可以直接在同一套 20ms 帧上继续完善全流式 ASR 和打断逻辑。
