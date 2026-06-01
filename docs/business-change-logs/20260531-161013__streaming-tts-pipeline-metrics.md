# Business Change Record

- Timestamp: 2026-05-31 16:10:13 +0800
- Feature/Module: streaming-tts-pipeline-metrics

## Change Direction
- From: TTS bridge processed each streamed dialog chunk in a single worker path, so synthesis and playback were tightly coupled and playback logs only exposed coarse synthesized/playing/completed states.
- To: TTS bridge starts per-chunk synthesis tasks and uses a session playback coordinator to consume audio in order, allowing later chunks to synthesize while earlier audio is still playing; playback metrics now expose task-started, first-audio, per-chunk playback, provider, sample rate, text length, and chunk sequence.

## Key Changes
- Added streaming TTS session state with per-chunk synthesis threads and ordered continuous playback coordination.
- Added detailed playback metric fields for provider, text length, sample rate, and chunk sequence.
- Added TTS lifecycle states tts_task_started, tts_first_audio, chunk_playing, and chunk_synthesis_completed.
- Updated TTS unit tests to verify one continuous aplay process, ordered audio output, and ahead-of-playback synthesis.

## Impacted Files
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/tts_bridge_node.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/core/envelopes.py`
- `ros2_ws/src/pi_voice_terminal/pi_voice_terminal/nodes/metrics_node.py`
- `tests/test_tts_bridge_node.py`
