from pi_voice_terminal.core.playback_control import (
    apply_playback_state,
    wake_detection_suppressed,
)


def test_wake_detection_is_suppressed_during_playback_without_barge_in() -> None:
    assert (
        wake_detection_suppressed(
            playback_active=True,
            playback_suppressed_until=0.0,
            noise_suppressed_until=0.0,
            now=10.0,
            barge_in_enabled=False,
            allow_barge_in=False,
        )
        is True
    )


def test_wake_detection_can_continue_during_playback_when_barge_in_enabled() -> None:
    assert (
        wake_detection_suppressed(
            playback_active=True,
            playback_suppressed_until=0.0,
            noise_suppressed_until=0.0,
            now=10.0,
            barge_in_enabled=True,
            allow_barge_in=True,
        )
        is False
    )


def test_interrupted_playback_does_not_extend_suppression_window() -> None:
    state = apply_playback_state(
        playback_active=True,
        playback_suppressed_until=12.5,
        state="interrupted",
        now=20.0,
        suppress_ms=2000,
    )

    assert state.playback_active is False
    assert state.playback_suppressed_until == 12.5


def test_streaming_tts_start_keeps_wake_detection_suppressed() -> None:
    state = apply_playback_state(
        playback_active=False,
        playback_suppressed_until=0.0,
        state="tts_task_started",
        now=20.0,
        suppress_ms=3000,
    )

    assert state.playback_active is True
    assert state.playback_suppressed_until == 23.0
