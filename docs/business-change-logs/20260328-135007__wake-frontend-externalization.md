# Business Change Log

- Timestamp: `2026-03-28 13:50:07`
- Feature: `wake-frontend-externalization`

## From

语音终端把唤醒监听、唤醒判断、唤醒后续采集、流式 ASR、对话和 TTS 都压在 `voice_terminal_node` 里完成。默认唤醒链依赖模板匹配或 `Whisper -> 文本判断`，主节点自己长期占用麦克风。

## To

语音终端改为“独立唤醒前端节点 + 主会话节点”架构。`wake_word_node` 单独负责常驻监听、音频前处理、VAD、专用唤醒后端优先选择 `sherpa-onnx`，命中后释放麦克风并发布唤醒事件；`voice_terminal_node` 只接收唤醒事件并接管后续流式 ASR、对话、TTS 和外设动作。

## Key Changes

- 新增 `sherpa-onnx` 唤醒后端封装，支持模型目录解析、关键词文件自动生成和运行期可选加载。
- `wake_word_node` 改成独立唤醒前端，支持 `sherpa_onnx -> template_kws -> whisper_fallback` 的降级初始化顺序。
- `wake_word_node` 在命中后写出预缓存/交接音频并发布 `/assistant/wake_event`，不再自己做唤醒后跟随 ASR。
- `voice_terminal_node` 新增外部唤醒事件订阅，收到事件后复用现有流式 ASR 会话链，并把唤醒前端提供的预缓存音频拼到正式会话前面。
- `assistant.launch.py` 改为同时启动 `wake_word_node`、`voice_terminal_node` 和 `metrics_node`。
- 容器和配置新增唤醒模型目录、`sherpa-onnx` 依赖、关键词文件和唤醒预缓存参数。

## Impacted Files

- `compose.yaml`
- `docker/ros2_app/Dockerfile`
- `ros2_ws/src/pi_voice_terminal/launch/assistant.launch.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/kws_sherpa.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_kws_sherpa.py`

## Summary

这次变更把项目从“一体化主节点唤醒”切到了更接近 `xiaozhi-esp32` 的运行方式。当前代码已经具备独立唤醒前端、预缓存音频交接和 `sherpa-onnx` 优先的运行骨架；真正启用 `sherpa-onnx` 还需要在运行环境里放入对应唤醒模型并重建 `ros2_app` 镜像。
