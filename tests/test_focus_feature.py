from __future__ import annotations

from pathlib import Path

from pi_voice_terminal.core.contracts import SkillAction
from pi_voice_terminal.core.envelopes import FocusCommandEnvelope, FocusObservationEnvelope
from pi_voice_terminal.core.focus import FocusLogWriter, FocusRules, FocusSession, FocusState
from pi_voice_terminal.core.local_intent import LocalIntentFastPath


def test_local_intent_starts_custom_focus_session() -> None:
    match = LocalIntentFastPath().match("开始 45 分钟专注", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [
        SkillAction(
            name="start_focus_session",
            arguments={"duration_minutes": 45, "mode": "deep_work"},
        )
    ]


def test_local_intent_focus_status_is_not_captured_by_device_status() -> None:
    match = LocalIntentFastPath().match("专注状态怎么样", session_id="s1")

    assert match is not None
    assert match.dialog.actions == [SkillAction(name="query_focus_status", arguments={})]


def test_focus_envelopes_round_trip() -> None:
    command = FocusCommandEnvelope(
        command="start",
        created_at_ms=100,
        duration_minutes=25,
        mode="pomodoro",
    )
    observation = FocusObservationEnvelope(
        created_at_ms=120,
        person_present=True,
        phone_present=False,
        person_distance_cm=48.2,
        confidence=0.7,
    )

    assert FocusCommandEnvelope.from_json(command.to_json()).duration_minutes == 25
    parsed_observation = FocusObservationEnvelope.from_json(observation.to_json())
    assert parsed_observation.person_present is True
    assert parsed_observation.phone_present is False
    assert parsed_observation.person_distance_cm == 48.2


def test_focus_session_counts_phone_missing_after_grace() -> None:
    session = FocusSession(
        focus_session_id="f1",
        target_minutes=1,
        started_at_ms=1000,
        rules=FocusRules(away_grace_seconds=10, phone_grace_seconds=5, recovery_seconds=0),
    )

    assert session.apply_observation(now_ms=1000, person_present=True, phone_present=True) == []
    assert session.state is FocusState.FOCUSING
    assert session.apply_observation(now_ms=2000, person_present=True, phone_present=False) == []
    events = session.apply_observation(now_ms=7000, person_present=True, phone_present=False)

    assert events == ["phone_missing"]
    assert session.state is FocusState.WARNING
    assert session.counters.phone_missing_count == 1


def test_focus_log_writer_appends_jsonl(tmp_path: Path) -> None:
    session = FocusSession(focus_session_id="f1", target_minutes=1, started_at_ms=1000)
    stats = session.stop(2000)
    log_path = tmp_path / "focus_sessions.jsonl"

    FocusLogWriter(str(log_path)).append(stats)

    assert '"focus_session_id": "f1"' in log_path.read_text(encoding="utf-8")
