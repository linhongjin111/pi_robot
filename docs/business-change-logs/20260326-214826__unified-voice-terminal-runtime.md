# Business Change Log

- Timestamp: 2026-03-26 21:48:26
- Feature: unified voice terminal runtime

## From

默认语音链路由多个 ROS2 节点串联：

- `audio_io_node`
- `wake_vad_node`
- `wake_word_node`
- `session_manager_node`
- `asr_bridge_node`
- `openclaw_bridge_node`
- `action_executor_node`
- `tts_bridge_node`

这种设计便于分层验证，但热路径里存在多次 topic 往返、状态跨节点同步和文件级串联，端到端响应速度受限。

## To

默认语音链路改为单一统一运行时：

- `voice_terminal_node` 负责录音、唤醒词、VAD、状态机、ASR、OpenClaw、设备侧 MCP、本地动作、TTS 和播放控制
- `metrics_node` 负责观测与指标
- 旧节点保留为兼容层，但不再是默认 launch 热路径

## Key Changes

- 新增 `voice_terminal_node`，把原来跨多个节点的热路径收敛到单节点内部
- 新增设备侧 MCP 工具层入口，支持 `initialize`、`tools/list`、`tools/call`
- 默认 launch 切到 `voice_terminal_node + metrics_node`
- 统一节点继续复用现有 `Whisper/OpenClaw/Piper` 本地后端，先完成架构迁移
- 外设动作统一通过 MCP 工具映射到本地白名单执行器
- 保留 `/assistant/audio_capture`、`/assistant/audio_segment`、`/assistant/asr_text`、`/assistant/dialog_reply`、`/assistant/action_result`、`/assistant/playback_state`、`/assistant/state` 等观测面 topic

## Impacted Files

- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/mcp.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/topics.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `ros2_ws/src/pi_voice_terminal/launch/assistant.launch.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `.env.example`
- `tests/test_mcp_server.py`
- `README.md`
- `docs/architecture.md`

## Summary

这次变更把项目默认架构从“多节点文件流水线”切到“小智式统一运行时 + 设备侧 MCP 工具层”，目标是在不替换现有本地后端的前提下，先把设备侧热路径压短、把外设控制收敛到统一工具协议上。
