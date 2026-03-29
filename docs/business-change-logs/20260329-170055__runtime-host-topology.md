# Business Change Record

- Timestamp: 2026-03-29 17:00:55 +0800
- Feature/Module: runtime-host-topology
- Summary: Align runtime behavior with the architecture doc's multi-node control plane.

## Change Direction
- From: 默认 launch 已拆成多节点，但兼容入口 voice_terminal_node 仍然承载旧的单节点热路径；唤醒确认播报只靠 sleep 协调，兼容入口和 launch 的节点清单也各自维护。
- To: voice_terminal_node 改为轻量宿主入口，兼容命令和默认 launch 都收敛到同一份运行时拓扑；唤醒确认播报由 audio_frontend_node 等待真实播放结束后再开始 follow-up capture。

## Key Changes
- 新增共享 runtime_topology，作为默认 ROS 运行时节点清单的单一事实来源。
- 将 voice_terminal_node 收敛为多节点宿主进程，直接装配 wake/session/audio/llm/tool/tts/metrics 节点。
- audio_frontend_node 在唤醒确认语场景下等待 playback terminal state，避免确认语与 follow-up capture 叠录。
- tts_bridge_node 改进了中断后丢弃逻辑，避免同 session_id 的后续新请求被永久丢弃。
- metrics_node 增加 dialog_chunk 指标，便于观测流式回复链路。

## Impacted Files
- `README.md`
- `ros2_ws/src/pi_voice_terminal/launch/assistant.launch.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/runtime_topology.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_runtime_topology.py`
