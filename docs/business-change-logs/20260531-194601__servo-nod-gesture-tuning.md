# Business Change Record

- Timestamp: 2026-05-31 19:46:01 +0800
- Feature/Module: servo-nod-gesture-tuning

## Change Direction
- From: 点头动作默认1次，幅度约向下12度、向上8度。
- To: 点头意图默认执行2次，硬件点头幅度增大到约向下18度、向上12度，并继续受舵机角度边界保护。

## Key Changes
- 将TrackingServoAdapter.nod默认count改为2。
- 将本地意图里的点头默认count改为2。
- 增大vision_tracking_node中servo_nod的tilt上下幅度。

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/adapters/servo_adapter.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/vision_tracking_node.py`
- `tests/test_focus_feature.py`
