# Business Change Record

- Timestamp: 2026-06-02 09:31:45 +0800
- Feature/Module: voice-tool-speech-action-decoupling

## Change Direction
- From: 带工具动作的回复可能把动作确认当成主要语音输出，模型返回动作时容易只播报好的或正在点头，工具成功后也可能补播确认语。
- To: 语音回复先自然回答用户问题，工具动作作为辅助表达并行执行；工具成功只记录执行结果，不再额外抢占或替换语音回复。

## Key Changes
- 强化 LLM/本地动作规划提示词，要求 reply_text 必须先回答天气、知识、喜好、闲聊等用户问题，动作不能替代回答。
- 会话编排在收到 DialogReply 时同时发布 TTS 请求和 ToolCall 请求，工具成功不再追加播报。
- 状态机收到带动作的 DIALOG_READY 后直接进入 SPEAKING，使语音播放与动作执行可以并行。
- 补充测试覆盖非流式回答加点头动作、流式动作成功不重复播报、状态机并行动作语义。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/state_machine.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_contracts_and_state_machine.py`
- `tests/test_session_orchestrator_node.py`
