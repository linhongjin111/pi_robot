## Timestamp
2026-03-28 16:06:19 +0800

## Feature / Module
Wake acknowledgement prompt during live wake follow-up

## From
After wake word detection, the assistant moved directly into the live follow-up capture session without any spoken acknowledgement, so the user had no immediate audible confirmation that wake-up succeeded.

## To
After wake word detection, the assistant now starts the live follow-up capture session and asynchronously plays a short acknowledgement prompt, defaulting to `我在，请讲`, without routing that prompt through the normal dialog playback-complete state transition.

## Key Changes
- Added configurable wake acknowledgement settings: `ASSISTANT_WAKE_ACK_ENABLED` and `ASSISTANT_WAKE_ACK_TEXT`.
- Triggered a dedicated asynchronous wake acknowledgement playback path immediately after starting the wake follow-up session.
- Kept the acknowledgement playback outside the normal dialog playback completion path so it does not behave like a full assistant reply.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/config.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/voice_terminal_node.py`
- `tests/test_clients_and_envelopes.py`

## Summary
This change gives the user immediate spoken feedback that wake-up succeeded while preserving the fully streaming wake-follow-up capture flow.
