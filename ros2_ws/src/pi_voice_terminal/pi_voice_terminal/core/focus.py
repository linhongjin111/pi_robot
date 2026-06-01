from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum
from time import time


def focus_now_ms() -> int:
    return int(time() * 1000)


class FocusState(str, Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    FOCUSING = "focusing"
    WARNING = "warning"
    BREAK = "break"
    FINISHED = "finished"


@dataclass(frozen=True)
class FocusRules:
    away_grace_seconds: int = 10
    phone_grace_seconds: int = 5
    recovery_seconds: int = 5
    unstable_grace_seconds: int = 3


@dataclass
class FocusCounters:
    away_count: int = 0
    phone_missing_count: int = 0
    unstable_count: int = 0


@dataclass
class FocusSessionStats:
    focus_session_id: str
    target_minutes: int
    started_at_ms: int
    ended_at_ms: int | None = None
    effective_seconds: int = 0
    away_count: int = 0
    phone_missing_count: int = 0
    unstable_count: int = 0

    @property
    def score(self) -> int:
        return max(0, 100 - self.away_count * 8 - self.phone_missing_count * 10 - self.unstable_count * 6)

    def to_log_record(self) -> dict[str, object]:
        return {
            "focus_session_id": self.focus_session_id,
            "started_at_ms": self.started_at_ms,
            "ended_at_ms": self.ended_at_ms,
            "target_minutes": self.target_minutes,
            "effective_seconds": self.effective_seconds,
            "away_count": self.away_count,
            "phone_missing_count": self.phone_missing_count,
            "unstable_count": self.unstable_count,
            "score": self.score,
        }


class FocusSession:
    def __init__(
        self,
        *,
        focus_session_id: str,
        target_minutes: int,
        started_at_ms: int,
        rules: FocusRules | None = None,
    ) -> None:
        self.focus_session_id = focus_session_id
        self.target_minutes = max(1, target_minutes)
        self.started_at_ms = started_at_ms
        self.state = FocusState.PREPARING
        self.rules = rules or FocusRules()
        self.counters = FocusCounters()
        self.effective_seconds = 0
        self._last_tick_ms = started_at_ms
        self._person_absent_since_ms: int | None = None
        self._phone_missing_since_ms: int | None = None
        self._unstable_since_ms: int | None = None
        self._normal_since_ms: int | None = None
        self._away_counted = False
        self._phone_counted = False
        self._unstable_counted = False
        self.person_present = True
        self.phone_present = True
        self.target_stable = True
        self.last_snapshot_path: str | None = None
        self.message = "准备开始专注。"

    @property
    def target_seconds(self) -> int:
        return self.target_minutes * 60

    @property
    def elapsed_seconds(self) -> int:
        return max(0, int((focus_now_ms() - self.started_at_ms) / 1000))

    @property
    def remaining_seconds(self) -> int:
        return max(0, self.target_seconds - self.effective_seconds)

    def pause(self) -> None:
        if self.state in {FocusState.FOCUSING, FocusState.WARNING, FocusState.PREPARING}:
            self.state = FocusState.BREAK
            self.message = "专注已暂停。"

    def resume(self, now_ms: int) -> None:
        if self.state is FocusState.BREAK:
            self.state = FocusState.PREPARING
            self._last_tick_ms = now_ms
            self.message = "继续专注，正在检查状态。"

    def stop(self, now_ms: int) -> FocusSessionStats:
        self._tick(now_ms)
        self.state = FocusState.FINISHED
        return self.stats(ended_at_ms=now_ms)

    def apply_observation(
        self,
        *,
        now_ms: int,
        person_present: bool,
        phone_present: bool,
        snapshot_path: str | None = None,
    ) -> list[str]:
        self._tick(now_ms)
        self.person_present = person_present
        self.phone_present = phone_present
        if snapshot_path:
            self.last_snapshot_path = snapshot_path

        events: list[str] = []
        if self.state is FocusState.BREAK:
            return events
        self._unstable_since_ms = None
        self._unstable_counted = False

        if person_present:
            self._person_absent_since_ms = None
            self._away_counted = False
        else:
            if self._person_absent_since_ms is None:
                self._person_absent_since_ms = now_ms
            if self._duration_exceeded(now_ms, self._person_absent_since_ms, self.rules.away_grace_seconds):
                if not self._away_counted:
                    self.counters.away_count += 1
                    events.append("away")
                    self._away_counted = True

        if phone_present:
            self._phone_missing_since_ms = None
            self._phone_counted = False
        else:
            if self._phone_missing_since_ms is None:
                self._phone_missing_since_ms = now_ms
            if self._duration_exceeded(
                now_ms, self._phone_missing_since_ms, self.rules.phone_grace_seconds
            ):
                if not self._phone_counted:
                    self.counters.phone_missing_count += 1
                    events.append("phone_missing")
                    self._phone_counted = True

        has_problem = self._has_active_problem(now_ms)
        if has_problem:
            self.state = FocusState.WARNING
            self._normal_since_ms = None
            self.message = self._warning_message(now_ms)
        else:
            if self._normal_since_ms is None:
                self._normal_since_ms = now_ms
            if self.state in {FocusState.PREPARING, FocusState.WARNING} and self._duration_exceeded(
                now_ms, self._normal_since_ms, self.rules.recovery_seconds
            ):
                if self.state is FocusState.WARNING:
                    events.append("recovered")
                self.state = FocusState.FOCUSING
                self.message = "状态正常，正在专注。"

        if self.effective_seconds >= self.target_seconds:
            self.state = FocusState.FINISHED
            events.append("finished")
            self.message = "本次专注已完成。"

        return events

    def apply_tracking_condition(
        self,
        *,
        now_ms: int,
        person_present: bool,
        target_stable: bool,
        snapshot_path: str | None = None,
    ) -> list[str]:
        self._tick(now_ms)
        self.person_present = person_present
        self.phone_present = True
        self.target_stable = target_stable
        if snapshot_path:
            self.last_snapshot_path = snapshot_path

        events: list[str] = []
        if self.state is FocusState.BREAK:
            return events

        self._phone_missing_since_ms = None
        self._phone_counted = False

        if person_present:
            self._person_absent_since_ms = None
            self._away_counted = False
        else:
            if self._person_absent_since_ms is None:
                self._person_absent_since_ms = now_ms
            if self._duration_exceeded(now_ms, self._person_absent_since_ms, self.rules.away_grace_seconds):
                if not self._away_counted:
                    self.counters.away_count += 1
                    events.append("away")
                    self._away_counted = True

        if target_stable:
            self._unstable_since_ms = None
            self._unstable_counted = False
        else:
            if self._unstable_since_ms is None:
                self._unstable_since_ms = now_ms
            if self._duration_exceeded(
                now_ms,
                self._unstable_since_ms,
                self.rules.unstable_grace_seconds,
            ):
                if not self._unstable_counted:
                    self.counters.unstable_count += 1
                    events.append("unstable")
                    self._unstable_counted = True

        has_problem = self._has_active_problem(now_ms)
        if has_problem:
            self.state = FocusState.WARNING
            self._normal_since_ms = None
            self.message = self._warning_message(now_ms)
        else:
            if self._normal_since_ms is None:
                self._normal_since_ms = now_ms
            if self.state in {FocusState.PREPARING, FocusState.WARNING} and self._duration_exceeded(
                now_ms, self._normal_since_ms, self.rules.recovery_seconds
            ):
                if self.state is FocusState.WARNING:
                    events.append("recovered")
                self.state = FocusState.FOCUSING
                self.message = "目标稳定，正在专注。"

        if self.effective_seconds >= self.target_seconds:
            self.state = FocusState.FINISHED
            events.append("finished")
            self.message = "本次专注已完成。"

        return events

    def stats(self, *, ended_at_ms: int | None = None) -> FocusSessionStats:
        return FocusSessionStats(
            focus_session_id=self.focus_session_id,
            target_minutes=self.target_minutes,
            started_at_ms=self.started_at_ms,
            ended_at_ms=ended_at_ms,
            effective_seconds=self.effective_seconds,
            away_count=self.counters.away_count,
            phone_missing_count=self.counters.phone_missing_count,
            unstable_count=self.counters.unstable_count,
        )

    def to_state_payload(self) -> dict[str, object]:
        return {
            "focus_session_id": self.focus_session_id,
            "state": self.state.value,
            "target_minutes": self.target_minutes,
            "elapsed_seconds": self.elapsed_seconds,
            "effective_seconds": self.effective_seconds,
            "remaining_seconds": self.remaining_seconds,
            "person_present": self.person_present,
            "phone_present": self.phone_present,
            "away_count": self.counters.away_count,
            "phone_missing_count": self.counters.phone_missing_count,
            "unstable_count": self.counters.unstable_count,
            "last_snapshot_path": self.last_snapshot_path,
            "message": self.message,
        }

    def _tick(self, now_ms: int) -> None:
        if self.state is FocusState.FOCUSING:
            delta_ms = max(0, now_ms - self._last_tick_ms)
            self.effective_seconds += int(delta_ms / 1000)
        self._last_tick_ms = now_ms

    def _has_active_problem(self, now_ms: int) -> bool:
        return (
            self._person_absent_since_ms is not None
            and self._duration_exceeded(now_ms, self._person_absent_since_ms, self.rules.away_grace_seconds)
        ) or (
            self._phone_missing_since_ms is not None
            and self._duration_exceeded(now_ms, self._phone_missing_since_ms, self.rules.phone_grace_seconds)
        ) or (
            self._unstable_since_ms is not None
            and self._duration_exceeded(now_ms, self._unstable_since_ms, self.rules.unstable_grace_seconds)
        )

    def _warning_message(self, now_ms: int) -> str:
        if self._person_absent_since_ms is not None and self._duration_exceeded(
            now_ms, self._person_absent_since_ms, self.rules.away_grace_seconds
        ):
            return "检测到你离开座位，专注计时已暂停。"
        if self._phone_missing_since_ms is not None and self._duration_exceeded(
            now_ms, self._phone_missing_since_ms, self.rules.phone_grace_seconds
        ):
            return "检测到手机不在指定区域，请放回手机托架。"
        if self._unstable_since_ms is not None and self._duration_exceeded(
            now_ms, self._unstable_since_ms, self.rules.unstable_grace_seconds
        ):
            return "检测到目标持续大幅移动，专注状态不稳定。"
        return "检测到专注环境异常。"

    def _duration_exceeded(self, now_ms: int, since_ms: int, seconds: int) -> bool:
        return now_ms - since_ms >= max(0, seconds) * 1000


@dataclass(frozen=True)
class FocusLogWriter:
    path: str

    def append(self, stats: FocusSessionStats) -> None:
        from pathlib import Path

        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as writer:
            writer.write(json.dumps(stats.to_log_record(), ensure_ascii=False) + "\n")


def dataclass_to_json(instance: object) -> str:
    return json.dumps(asdict(instance), ensure_ascii=False)
