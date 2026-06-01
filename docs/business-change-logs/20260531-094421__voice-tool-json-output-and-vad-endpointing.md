# Business Change Record

- Timestamp: 2026-05-31 09:44:21 +0800
- Feature/Module: voice-tool-json-output-and-vad-endpointing

## Change Direction
- From: 本地动作规划请求主要依赖模型自发返回 tool_calls 或可解析 JSON；唤醒后停止说话截断阈值为 1800ms，跟随录音最长 5 秒。
- To: 本地动作规划请求在 DeepSeek Chat Completions 中启用 JSON Output response_format；唤醒后连续静音 1000ms 即截断，跟随录音最长 4 秒，并启用 local_first 本地意图优先。

## Key Changes
- 对本地动作规划器请求增加 response_format={type: json_object}，提升 set_led 等动作 JSON 解析稳定性。
- 将 ASSISTANT_RUNTIME_MODE 设置为 local_first，让开灯等确定性设备控制优先本地生成 action。
- 将唤醒后静音截断从 1800ms 调整为 1000ms，跟随最大时长从 5s 调整为 4s。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `tests/test_clients_and_envelopes.py`
- `.env`
