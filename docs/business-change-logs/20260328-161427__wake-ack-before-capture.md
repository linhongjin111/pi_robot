## Timestamp
2026-03-28 16:14:27 +0800

## Feature / Module
Wake acknowledgement sequencing before live capture

## From
After wake word detection, the assistant started live follow-up capture immediately and played the acknowledgement prompt in parallel, so user speech could begin before the spoken confirmation finished.

## To
After wake word detection, the assistant now plays the wake acknowledgement prompt first and only starts the live follow-up capture after the prompt finishes.

## Key Changes
- Moved wake acknowledgement playback to run synchronously before the live wake follow-up session starts.
- Kept the session state in `LISTENING` during the acknowledgement step so the wake front-end does not re-acquire the microphone during the handoff window.
- Preserved the configurable acknowledgement text and enable switch.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`

## Summary
This change matches a confirmation-first interaction model: the device says `我在，请讲`, then starts listening for the user's actual question.
