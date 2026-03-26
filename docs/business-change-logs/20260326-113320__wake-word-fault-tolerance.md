# Business Change Record

- Timestamp: 2026-03-26 11:33:20 +0800
- Feature/Module: wake word fault tolerance
- Summary: 将主唤醒词调整为 `小派你好`，并为端侧文本唤醒链路增加别名匹配、连接词剥离和轻量模糊匹配，提升树莓派本地 ASR 误识别场景下的命中率。

## Change Direction
- From: 唤醒词仅支持对主短词做精确前缀匹配，只要本地 ASR 把 `小派` 识别成 `好拍`、`我怕` 等近音词，整轮交互就会失败。
- To: 唤醒词改为更稳定的固定短语 `小派你好`，同时支持别名列表、长候选优先、连接词剥离和可配置编辑距离容错，即使 ASR 出现少量错词仍可进入主对话链路。

## Key Changes
- 将唤醒词运行配置升级为 `小派你好`，并支持 `ASSISTANT_WAKE_WORD_ALIASES`。
- 新增 `ASSISTANT_WAKE_WORD_MAX_EDIT_DISTANCE`，允许对唤醒词前缀做轻量模糊匹配。
- 匹配逻辑改为长候选优先，并在匹配后剥离 `你好`、`您好`、`啊` 等连接词。
- 在 `wake_word_node` 中补充候选未命中日志和命中方式日志，便于继续扩展别名词表。

## Impacted Files
- `.env`
- `.env.example`
- `compose.yaml`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/wake_word.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`
- `tests/test_wake_word.py`
- `docs/learning-wake-word-fault-tolerance.md`
