# Business Change Record

- Timestamp: 2026-06-02 09:44:24 +0800
- Feature/Module: llm-answer-toolcall-prompt-guard

## Change Direction
- From: 模型调用动作工具时仍可能只返回好的、收到或正在点头这类执行确认，导致普通问答被动作替代。
- To: 系统提示明确要求即使调用工具也必须完整回答用户问题，tool_calls/actions 只作为附加动作；天气等普通问答不能用舵机动作或简短确认替代。

## Key Changes
- 强化默认助手 prompt，要求调用工具时文字回答仍然完整回答用户问题。
- 强化结构化动作规划 prompt，要求回答类问题不能只输出好的、已完成、正在点头或正在摇头。
- 为实时天气类问题增加无天气工具时的明确回答策略，禁止用舵机动作替代回答。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
