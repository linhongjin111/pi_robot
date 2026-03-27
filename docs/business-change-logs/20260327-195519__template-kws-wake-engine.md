# Business Change Log

- Timestamp: `2026-03-27 19:55:19`
- Feature/Module: `wake word / template kws`

## From

- 唤醒候选段进入后，统一节点先调用 Whisper 转写，再用文本前缀/模糊匹配判断是否命中唤醒词。
- 运行时唤醒是否成功依赖 ASR 对中文短唤醒词的识别质量。

## To

- 唤醒候选段进入后，统一节点默认优先使用本地模板 KWS 直接做音频匹配，不再把 Whisper 作为唤醒热路径的首选判定器。
- 如果本地模板目录为空，节点会从历史 `wake_word` 日志中筛选纯唤醒样本自动自举模板；`auto` 模式下仅在模板不可用时才回退到 `whisper_fallback`。

## Key Changes

- 新增模板 KWS 引擎，基于时频特征、DTW 和音频签名相似度完成唤醒判定。
- 新增历史唤醒日志模板自举逻辑，复用已有唤醒录音生成本地模板库。
- 统一节点启动时会解析唤醒引擎模式，并在运行时记录实际生效的唤醒引擎。
- 补充配置项、容器依赖和单元测试，覆盖模板 KWS 命中、拒识和模板自举。

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/kws.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_kws.py`
- `pyproject.toml`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `docker/ros2_app/Dockerfile`
- `.env.example`
- `compose.yaml`
- `README.md`

## Summary

- 第一阶段已把唤醒词从 ASR 热路径中独立出来，后续阶段可以在不改会话状态机的前提下继续替换 VAD、前处理和输入流链路。
