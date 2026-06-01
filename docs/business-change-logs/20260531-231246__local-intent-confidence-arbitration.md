# Business Change Record

- Timestamp: 2026-05-31 23:12:46 +0800
- Feature/Module: local-intent-confidence-arbitration

## Change Direction
- From: LocalIntentFastPath 命中关键词后直接截走 ASR 文本并执行工具，疑问、条件、情感表达可能被误判成本地设备命令。
- To: LocalIntentFastPath 先生成候选动作，再根据命令性、短句、疑问词、条件词、情感词和否定表达计算置信度；只有高置信明确命令才本地执行，低置信表达继续交给 LLM。

## Key Changes
- 为 LocalIntentMatch 增加 confidence、intent_type 和 reasons 字段。
- 新增本地候选动作打分逻辑，疑问/条件/情感/非命令否定会降低本地执行置信度。
- 增加情感、条件、疑问设备短语不被本地截走的回归测试。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `tests/test_focus_feature.py`
