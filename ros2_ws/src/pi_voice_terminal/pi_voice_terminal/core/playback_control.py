from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PlaybackControlState:
    playback_active: bool
    playback_suppressed_until: float


def wake_detection_suppressed(
    *,
    playback_active: bool,
    playback_suppressed_until: float,
    noise_suppressed_until: float,
    now: float,
    barge_in_enabled: bool,
    allow_barge_in: bool = False,
) -> bool:
    if playback_active:
        return not (barge_in_enabled and allow_barge_in)
    return now < playback_suppressed_until or now < noise_suppressed_until


def apply_playback_state(
    *,
    playback_active: bool,
    playback_suppressed_until: float,
    state: str,
    now: float,
    suppress_ms: int,
) -> PlaybackControlState:
    suppressed_until = playback_suppressed_until
    if state in {"synthesized", "tts_task_started", "tts_first_audio", "playing", "chunk_playing"}:
        return PlaybackControlState(
            playback_active=True,
            playback_suppressed_until=max(
                suppressed_until,
                now + (suppress_ms / 1000),
            ),
        )
    if state in {"completed", "failed"}:
        return PlaybackControlState(
            playback_active=False,
            playback_suppressed_until=max(
                suppressed_until,
                now + (suppress_ms / 1000),
            ),
        )
    if state == "interrupted":
        return PlaybackControlState(
            playback_active=False,
            playback_suppressed_until=suppressed_until,
        )
    return PlaybackControlState(
        playback_active=playback_active,
        playback_suppressed_until=playback_suppressed_until,
    )
