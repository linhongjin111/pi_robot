# Business Change Record

- Timestamp: 2026-06-02 10:23:57 +0800
- Feature/Module: toolcall-only-reply-guard

## Change Direction
- From: LLM 返回工具调用但没有文字内容时，本地路由会把空回复兜底成好的，导致点头/摇头等动作触发时用户听到好的，像是动作替代了回答。
- To: LLM 工具调用没有文字回答时，本地不再生成好的；会话编排会丢弃空文字附带的动作并播报未组织好回答，避免动作单独替代回答。

## Key Changes
- 移除 LLMRouter 和 LlmRouterNode 中空回复自动兜底为好的的逻辑。
- 会话编排层拦截 actions 非空但 reply_text 为空的回复，丢弃动作并提示重新表达。
- 增加 toolcall-only SSE、router、session orchestrator 回归测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/llm_router.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/llm_router_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/session_orchestrator_node.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_architecture_layers.py`
- `tests/test_session_orchestrator_node.py`
