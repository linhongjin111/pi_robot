# Business Change Record

- Timestamp: 2026-06-02 06:21:52 +0800
- Feature/Module: continuous-conversation-context

## Change Direction
- From: 语音助手每次唤醒后只完成单轮问答，播放完成后回到 IDLE；LLM 请求只携带当前用户文本。
- To: 语音助手一次唤醒后可以在同一 conversation 内自动进入后续监听，多轮 turn 共享短期上下文，并通过结束语、空输入、轮数或时长限制退出。

## Key Changes
- 新增 conversation_id/turn_index 贯穿采音、ASR、LLM、TTS 和播放状态 envelope。
- Session Orchestrator 维护短期 ConversationContext 和 ConversationMemory，播放完成后按策略自动发布 continuous_followup 采音请求。
- LLM Router 使用 conversation_id 作为 provider session key，并向 OpenAI-compatible HTTP 请求注入当前 conversation 的最近上下文。
- 新增连续对话环境变量和单元测试覆盖 follow-up、结束语和上下文隔离行为。

## Impacted Files
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/conversation.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/state_machine.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/llm_router.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/base.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/protocols/openai_http.py`
- `tests/test_contracts_and_state_machine.py`
- `tests/test_session_orchestrator_node.py`
