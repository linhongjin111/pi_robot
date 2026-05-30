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


class LocalIntentFastPath:
    def match(self, text: str, *, session_id: str) -> LocalIntentMatch | None:
        normalized = to_simplified_chinese_text((text or "").strip()).lower()
        if not normalized:
            return None

        focus_action = self._extract_focus_action(normalized)
        if focus_action is not None:
            name, arguments, reply_text = focus_action
            return LocalIntentMatch(
                route_type="local_fast_path",
                dialog=DialogReply(
                    reply_text=reply_text,
                    actions=[SkillAction(name=name, arguments=arguments)],
                    session_id=session_id,
                ),
            )

        if self._looks_like_status_query(normalized):
            return LocalIntentMatch(
                route_type="local_fast_path",
                dialog=DialogReply(
                    reply_text="好的，正在查询设备状态。",
                    actions=[SkillAction(name="query_status", arguments={})],
                    session_id=session_id,
                ),
            )

        volume_level = self._extract_volume_level(normalized)
        if volume_level is not None:
            return LocalIntentMatch(
                route_type="local_fast_path",
                dialog=DialogReply(
                    reply_text=f"好的，音量已调整到 {volume_level}%。",
                    actions=[SkillAction(name="set_volume", arguments={"level": volume_level})],
                    session_id=session_id,
                ),
            )

        led_action = self._extract_led_action(normalized)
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
            return LocalIntentMatch(
                route_type="local_fast_path",
                dialog=DialogReply(
                    reply_text=reply_text,
                    actions=[SkillAction(name="set_led", arguments=arguments)],
                    session_id=session_id,
                ),
            )

        if "舵机" in normalized or "servo" in normalized:
            return LocalIntentMatch(
                route_type="local_fast_path",
                dialog=DialogReply(
                    reply_text="好的，正在摆动舵机。",
                    actions=[SkillAction(name="servo_wave", arguments={"count": 1})],
                    session_id=session_id,
                ),
            )

        return None

    def _looks_like_status_query(self, text: str) -> bool:
        return any(token in text for token in ("设备状态", "系统状态", "当前状态", "状态如何", "状态"))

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
