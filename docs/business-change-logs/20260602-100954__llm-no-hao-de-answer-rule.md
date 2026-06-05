# Business Change Record

- Timestamp: 2026-06-02 10:09:54 +0800
- Feature/Module: llm-no-hao-de-answer-rule

## Change Direction
- From: prompt 已要求回答问题时不能只输出执行确认，但没有直接使用用户强调的不要用好的替代回答这条硬规则。
- To: 普通对话和结构化动作规划 prompt 都明确写入不要用好的替代回答，除非用户只是要求执行明确设备动作。

## Key Changes
- 在默认助手 system prompt 增加不要用好的替代回答的直白规则。
- 在本地动作规划 prompt 增加同样规则，避免 reply_text 用好的替代真实回答。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
