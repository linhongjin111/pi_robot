## Timestamp
2026-03-28 18:30:37 +0800

## Feature / Module
ASR simplified-Chinese normalization for local device control

## From
Whisper recognition results were passed downstream as-is, so mixed traditional-Chinese output such as `大開紅色的燈` did not match the local action keyword rules and the assistant replied in natural language without emitting control actions.

## To
ASR text is now normalized to simplified Chinese before downstream use, and local action detection also evaluates normalized text, so mixed traditional-Chinese recognition can still enter the structured local-control path and trigger device actions.

## Key Changes
- Added a shared Chinese text normalization module with optional `OpenCC` support and a built-in traditional-to-simplified fallback map.
- Normalized Whisper file transcription and Whisper streaming events before they reach dialog and action-planning logic.
- Updated local action intent detection so traditional-Chinese control phrases can still trigger the structured `set_led` flow.
- Added tests covering traditional-Chinese action requests and streaming/file ASR normalization.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/text_normalization.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/clients.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/live_asr.py`
- `docker/ros2_app/Dockerfile`
- `pyproject.toml`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `tests/test_clients_and_envelopes.py`
- `tests/test_live_asr.py`

## Summary
This change keeps the existing GPIO/device execution path intact while fixing a language-normalization gap between ASR output and local action matching, improving the success rate of spoken device control in Chinese.
