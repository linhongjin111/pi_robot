from __future__ import annotations

import re
from dataclasses import dataclass

from .contracts import DialogReply, SkillAction, normalize_led_color
from .text_normalization import to_simplified_chinese_text

_VOLUME_PATTERN = re.compile(r"(?:音量|声音).{0,8}?(\d{1,3})")
_FOCUS_MINUTES_PATTERN = re.compile(r"(\d{1,3})\s*(?:分钟|分)")


@dataclass(frozen=True)
class LocalIntentMatch:
    route_type: str
    dialog: DialogReply
    confidence: float = 1.0
    intent_type: str = "command"
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class _LocalIntentCandidate:
    reply_text: str
    actions: list[SkillAction]
    base_score: float
    intent_type: str = "command"
    allow_question: bool = False
    reasons: tuple[str, ...] = ()


class LocalIntentFastPath:
    def match(self, text: str, *, session_id: str) -> LocalIntentMatch | None:
        normalized = to_simplified_chinese_text((text or "").strip()).lower()
        if not normalized:
            return None

        focus_action = self._extract_focus_action(normalized)
        if focus_action is not None:
            name, arguments, reply_text = focus_action
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=reply_text,
                    actions=[SkillAction(name=name, arguments=arguments)],
                    base_score=0.78,
                    allow_question=name == "query_focus_status",
                    reasons=(f"focus action: {name}",),
                ),
                session_id=session_id,
            )

        if self._looks_like_status_query(normalized):
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text="好的，正在查询设备状态。",
                    actions=[SkillAction(name="query_status", arguments={})],
                    base_score=0.78,
                    allow_question=True,
                    reasons=("status query",),
                ),
                session_id=session_id,
            )

        tracking_action = self._extract_tracking_action(normalized)
        if tracking_action is not None:
            name, arguments, reply_text = tracking_action
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=reply_text,
                    actions=[SkillAction(name=name, arguments=arguments)],
                    base_score=0.70,
                    reasons=(f"tracking action: {name}",),
                ),
                session_id=session_id,
            )

        volume_level = self._extract_volume_level(normalized)
        led_action = self._extract_led_action(normalized)
        servo_action = self._extract_servo_action(normalized)
        device_actions: list[tuple[int, SkillAction, str]] = []
        if volume_level is not None:
            device_actions.append(
                (
                    self._first_token_index(normalized, ("音量", "声音")),
                    SkillAction(name="set_volume", arguments={"level": volume_level}),
                    f"音量已调整到 {volume_level}%",
                )
            )
        if led_action is not None:
            on, color = led_action
            arguments = {"on": on}
            if on and color:
                arguments["color"] = color
            device_actions.append(
                (
                    self._first_token_index(normalized, ("灯", "led", "指示灯", "颜色")),
                    SkillAction(name="set_led", arguments=arguments),
                    f"已打开{self._spoken_color(color)}灯" if on else "已关闭指示灯",
                )
            )
        if servo_action is not None:
            servo_action_name = self._extract_servo_action_name(normalized)
            device_actions.append(
                (
                    self._first_token_index(normalized, ("舵机", "servo")),
                    SkillAction(name=servo_action_name, arguments=servo_action),
                    self._servo_reply_fragment(servo_action_name),
                )
            )
        if len(device_actions) > 1:
            device_actions.sort(key=lambda item: item[0])
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=f"好的，{'，并'.join(item[2] for item in device_actions)}。",
                    actions=[item[1] for item in device_actions],
                    base_score=0.72,
                    reasons=("multiple device actions",),
                ),
                session_id=session_id,
            )

        if volume_level is not None:
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=f"好的，音量已调整到 {volume_level}%。",
                    actions=[SkillAction(name="set_volume", arguments={"level": volume_level})],
                    base_score=0.78,
                    reasons=("volume level specified",),
                ),
                session_id=session_id,
            )

        if led_action is not None:
            on, color = led_action
            reply_text = (
                f"好的，已打开{self._spoken_color(color)}灯。"
                if on
                else "好的，已关闭指示灯。"
            )
            arguments = {"on": on}
            if on and color:
                arguments["color"] = color
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=reply_text,
                    actions=[SkillAction(name="set_led", arguments=arguments)],
                    base_score=0.78 if color or not on else 0.72,
                    reasons=("led action",),
                ),
                session_id=session_id,
            )

        if servo_action is not None:
            servo_action_name = self._extract_servo_action_name(normalized)
            return self._candidate_to_match(
                normalized,
                _LocalIntentCandidate(
                    reply_text=f"好的，{self._servo_reply_fragment(servo_action_name)}。",
                    actions=[SkillAction(name=servo_action_name, arguments=servo_action)],
                    base_score=0.70,
                    reasons=(f"servo action: {servo_action_name}",),
                ),
                session_id=session_id,
            )

        return None

    def _candidate_to_match(
        self,
        text: str,
        candidate: _LocalIntentCandidate,
        *,
        session_id: str,
    ) -> LocalIntentMatch | None:
        score, reasons = self._score_candidate(text, candidate)
        if score < 0.75:
            return None
        return LocalIntentMatch(
            route_type="local_fast_path",
            dialog=DialogReply(
                reply_text=candidate.reply_text,
                actions=candidate.actions,
                session_id=session_id,
            ),
            confidence=score,
            intent_type=candidate.intent_type,
            reasons=tuple(reasons),
        )

    def _score_candidate(
        self,
        text: str,
        candidate: _LocalIntentCandidate,
    ) -> tuple[float, list[str]]:
        score = candidate.base_score
        reasons = list(candidate.reasons)

        if len(text) <= 12:
            score += 0.15
            reasons.append("short command")
        elif len(text) <= 20:
            score += 0.05
            reasons.append("compact command")

        if self._has_question_marker(text) and not candidate.allow_question:
            score -= 0.45
            reasons.append("question-like wording")
        if self._has_conditional_marker(text):
            score -= 0.35
            reasons.append("conditional wording")
        if self._has_emotional_marker(text):
            score -= 0.25
            reasons.append("emotional wording")
        if self._has_non_command_negation(text):
            score -= 0.25
            reasons.append("non-command negation")

        return max(0.0, min(1.0, score)), reasons

    def _has_question_marker(self, text: str) -> bool:
        return any(
            token in text
            for token in (
                "吗",
                "是不是",
                "为什么",
                "能不能",
                "可不可以",
                "要不要",
                "该不该",
                "你觉得",
                "好吗",
                "?",
                "？",
            )
        )

    def _has_conditional_marker(self, text: str) -> bool:
        return any(token in text for token in ("如果", "假如", "要是", "当", "除非"))

    def _has_emotional_marker(self, text: str) -> bool:
        return any(
            token in text
            for token in (
                "喜欢",
                "不喜欢",
                "讨厌",
                "爱",
                "想不想",
                "愿不愿意",
                "陪我",
            )
        )

    def _has_non_command_negation(self, text: str) -> bool:
        return any(token in text for token in ("不想", "不愿意", "是不是不"))

    def _looks_like_status_query(self, text: str) -> bool:
        return any(token in text for token in ("设备状态", "系统状态", "当前状态", "状态如何", "状态"))

    def _extract_tracking_action(self, text: str) -> tuple[str, dict[str, object], str] | None:
        tracking_targets = (
            "看着我",
            "盯着我",
            "跟踪我",
            "追踪我",
            "跟着我",
            "看我",
            "摄像头跟踪",
            "人脸跟踪",
        )
        mentions_tracking = any(token in text for token in tracking_targets)
        stop_tracking = mentions_tracking and any(
            token in text for token in ("停止", "关闭", "取消", "不要", "别", "不用")
        )
        if stop_tracking:
            return "stop_tracking", {}, "好的，已停止看着你。"
        if mentions_tracking:
            target_label = "face" if "人脸" in text else "person"
            return (
                "start_tracking",
                {"target_label": target_label},
                "好的，我会看着你。",
            )
        return None

    def _extract_volume_level(self, text: str) -> int | None:
        matched = _VOLUME_PATTERN.search(text)
        if matched is None:
            return None
        level = int(matched.group(1))
        if not 0 <= level <= 100:
            return None
        return level

    def _extract_led_action(self, text: str) -> tuple[bool, str | None] | None:
        mentions_light = any(token in text for token in ("灯", "led", "指示灯", "颜色"))
        if not mentions_light:
            return None

        is_off = any(token in text for token in ("关灯", "关闭", "熄灭", "关掉", "灭灯"))
        if is_off:
            return False, None

        is_on = any(token in text for token in ("开灯", "打开", "亮灯", "点亮"))
        if not is_on:
            return None

        for raw_color in ("红色", "红灯", "红", "绿色", "绿灯", "绿", "蓝色", "蓝灯", "蓝"):
            color = normalize_led_color(raw_color)
            if color and raw_color in text:
                return True, color
        return True, None

    def _extract_servo_action(self, text: str) -> dict[str, object] | None:
        if not self._mentions_servo(text):
            return None
        count = 2 if self._extract_servo_action_name(text) == "servo_nod" else 1
        return {"count": count}

    def _extract_servo_action_name(self, text: str) -> str:
        if any(token in text for token in ("点头", "上下", "上下来回", "点一下头", "nod")):
            return "servo_nod"
        if any(token in text for token in ("摇头", "左右", "左右摆", "左右摇", "shake")):
            return "servo_shake"
        return "servo_wave"

    def _mentions_servo(self, text: str) -> bool:
        return any(
            token in text
            for token in (
                "舵机",
                "servo",
                "点头",
                "摇头",
                "上下摆",
                "左右摆",
                "上下摇",
                "左右摇",
            )
        )

    def _servo_reply_fragment(self, action_name: str) -> str:
        if action_name == "servo_nod":
            return "正在点头"
        if action_name == "servo_shake":
            return "正在摇头"
        return "正在摆动舵机"

    def _first_token_index(self, text: str, tokens: tuple[str, ...]) -> int:
        indexes = [text.index(token) for token in tokens if token in text]
        return min(indexes) if indexes else len(text)

    def _spoken_color(self, color: str | None) -> str:
        if color == "red":
            return "红"
        if color == "green":
            return "绿"
        if color == "blue":
            return "蓝"
        return ""

    def _extract_focus_action(self, text: str) -> tuple[str, dict[str, object], str] | None:
        mentions_focus = any(token in text for token in ("专注", "番茄钟", "学习", "自习"))
        if not mentions_focus:
            return None

        if any(token in text for token in ("状态", "情况", "多久", "剩余", "进度")):
            return "query_focus_status", {}, "好的，正在查询专注状态。"

        if any(token in text for token in ("结束", "停止", "退出", "完成")):
            return "stop_focus_session", {}, "好的，正在结束本次专注。"

        if any(token in text for token in ("暂停", "休息")):
            return "pause_focus_session", {}, "好的，专注已暂停。"

        if any(token in text for token in ("继续", "恢复")):
            return "resume_focus_session", {}, "好的，继续专注。"

        if any(token in text for token in ("开始", "启动", "进入", "我要")):
            duration = 25 if "番茄钟" in text else 45
            matched = _FOCUS_MINUTES_PATTERN.search(text)
            if matched is not None:
                parsed = int(matched.group(1))
                if 1 <= parsed <= 180:
                    duration = parsed
            mode = "pomodoro" if "番茄钟" in text else "deep_work"
            return (
                "start_focus_session",
                {"duration_minutes": duration, "mode": mode},
                f"好的，已开始 {duration} 分钟专注。",
            )

        return None
