## Timestamp
2026-03-28 15:53:29 +0800

## Feature / Module
Wake front-end sherpa runtime and microphone handoff

## From
The wake front-end structure existed, but the runtime could not actually initialize Chinese sherpa keyword spotting because required tokenization dependencies were missing. After wake handoff, the front-end could also race to reopen the ALSA capture device before the main session claimed it.

## To
The runtime now includes the dependencies required to generate Chinese sherpa keyword token files, and the wake front-end holds off briefly after publishing a wake event so the main voice session can reliably claim the microphone on Raspberry Pi hardware.

## Key Changes
- Added `sentencepiece` and `pypinyin` to the ROS app runtime and package dependencies so `sherpa-onnx-cli text2token` can generate Chinese keyword files for `你好小派`.
- Added a local wake-to-session handoff block window in `wake_word_node` to avoid immediate microphone re-acquisition after publishing `wake_event`.
- Cleared the temporary handoff block when the assistant state returns to `IDLE`.

## Impacted Files
- `docker/ros2_app/Dockerfile`
- `ros2_ws/src/pi_voice_terminal/setup.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/wake_word_node.py`

## Summary
This change turns the new sherpa-based wake front-end from a structural refactor into a runnable path and reduces single-device microphone contention during wake handoff.
