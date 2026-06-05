# Business Change Record

- Timestamp: 2026-06-02 09:05:48 +0800
- Feature/Module: audio-frontend-noise-gating

## Change Direction
- From: Audio frontend accepted any captured segment with as few as two voiced VAD windows, allowing short noise or playback residue to reach ASR.
- To: Audio frontend rejects captured segments unless they meet configurable minimum voiced duration and voiced-window ratio, with stricter default VAD/noise suppression settings.

## Key Changes
- Added ASSISTANT_VAD_MIN_VOICE_MS and ASSISTANT_VAD_MIN_VOICE_RATIO to gate captured speech before ASR.
- Changed current runtime .env to enable noise suppression, use WebRTC VAD mode 2, and raise VAD_RMS_THRESHOLD to 500.
- Added tests for rejecting short noise and accepting sustained speech.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/audio_frontend_node.py`
- `.env`
- `.env.example`
- `compose.yaml`
- `tests/test_audio_frontend_node.py`
