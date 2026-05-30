# Business Change Record

- Timestamp: 2026-05-29 22:32:29 +0800
- Feature/Module: desk-focus-guardian

## Change Direction
- From: Pi Voice Terminal only supported generic voice assistant actions such as device status, volume, RGB LED, and servo placeholder control.
- To: Pi Voice Terminal supports a desk focus supervision scenario with voice-controlled focus sessions, HC-SR04 seat presence sensing, USB-camera phone ROI detection, RGB/TTS feedback, and JSONL focus reports.

## Key Changes
- Added focus command, observation, state, and event topics plus JSON envelopes.
- Added focus Tool Hub capabilities for start, pause, resume, stop, and status queries.
- Added focus sensor and guardian ROS2 nodes using HC-SR04 GPIO20/GPIO21 defaults and USB camera index 0.
- Added focus state machine, session scoring, logs, runtime topology entries, console scripts, and tests.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/focus.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_sensor_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/focus_guardian_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/capability_registry.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/local_intent.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/topics.py`
