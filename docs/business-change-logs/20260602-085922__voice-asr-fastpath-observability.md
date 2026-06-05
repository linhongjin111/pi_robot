# Business Change Record

- Timestamp: 2026-06-02 08:59:22 +0800
- Feature/Module: voice-asr-fastpath-observability

## Change Direction
- From: 误触发本地工具时，运行日志缺少 ASR 原文和 local_fast_path 命中动作，排查需要从工具审计和音频文件间接推断。
- To: session_orchestrator_node 在收到 ASR 文本时记录转写内容，并在 local_fast_path 命中时记录动作名，便于直接定位误触发来源。

## Key Changes
- 新增 asr_text 运行日志，包含 session、conversation、turn、trigger 和转写文本。
- 新增 local_fast_path_match 运行日志，包含命中的动作名和原始转写文本。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_session_orchestrator_node.py`
