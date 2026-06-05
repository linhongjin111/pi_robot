# Business Change Record

- Timestamp: 2026-06-02 08:56:36 +0800
- Feature/Module: focus-intent-asr-guard

## Change Direction
- From: ASR 默认提示会枚举开始专注和停止专注，本地 fast-path 也会把学习/自习类表达当作专注工具候选，误识别文本可能直接触发专注工具。
- To: ASR 默认提示要求按实际听到内容转写且不补全专注/番茄钟指令，本地 fast-path 只在明确提到专注或番茄钟时解析专注工具。

## Key Changes
- 移除默认 QWEN_ASR_PROMPT 中的开始专注/停止专注枚举，降低 ASR 对专注命令的补词偏置。
- 收紧 LocalIntentFastPath 专注意图触发词，学习/自习不再映射为 start/stop_focus_session。
- 新增测试覆盖番茄钟仍可触发、学习/自习不会触发专注工具。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `compose.yaml`
- `tests/test_focus_feature.py`
