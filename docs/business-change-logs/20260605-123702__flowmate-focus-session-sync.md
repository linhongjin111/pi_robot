# Business Change Record

- Timestamp: 2026-06-05 12:37:02 +0800
- Feature/Module: flowmate-focus-session-sync
- Summary: 接入 FlowMate 专注得分结束后同步链路。

## Change Direction
- From: 树莓派专注检测结束后只在本地发布和记录专注统计，FlowMate Web 端无法接收树莓派端已计算好的专注分数。
- To: 树莓派专注检测完成或停止时会发布最终统计，并在启用 FLOWMATE_SYNC_ENABLED 后通过设备接口同步专注分数，失败记录进入本地 JSONL 队列等待重试。

## Key Changes
- 扩展 FocusEventEnvelope，让 finished/stopped 事件携带分数、起止时间、有效专注秒数和异常计数。
- 新增 flowmate_sync_node，订阅 /assistant/focus_event 并 POST /api/device/focus-sessions，使用 X-Device-Token 鉴权。
- 新增 FlowMate 环境配置、console script 和运行拓扑开关，默认未启用以避免未配置设备误上传。
- 实现本地 flowmate_sync_pending.jsonl 失败队列和启动/定时重试，利用服务端幂等去重保证重复重试安全。
- 补充专注结束事件、字段映射、重试队列和运行拓扑测试。

## Impacted Files
- `.env.example`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_guardian_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/flowmate_sync_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/runtime_topology.py`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_flowmate_sync_node.py`
- `tests/test_focus_feature.py`
- `tests/test_runtime_topology.py`
