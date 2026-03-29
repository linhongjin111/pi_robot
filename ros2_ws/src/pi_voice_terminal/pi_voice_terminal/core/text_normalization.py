from __future__ import annotations

from functools import lru_cache

try:
    from opencc import OpenCC as _OpenCC
except Exception:  # pragma: no cover - optional dependency fallback
    _OpenCC = None


_FALLBACK_TRADITIONAL_TO_SIMPLIFIED = str.maketrans(
    {
        "燈": "灯",
        "開": "开",
        "關": "关",
        "紅": "红",
        "綠": "绿",
        "藍": "蓝",
        "黃": "黄",
        "橙": "橙",
        "顏": "颜",
        "聲": "声",
        "狀": "状",
        "態": "态",
        "設": "设",
        "備": "备",
        "請": "请",
        "說": "说",
        "幫": "帮",
        "對": "对",
        "話": "话",
        "讓": "让",
        "這": "这",
        "樣": "样",
        "門": "门",
        "電": "电",
        "視": "视",
        "風": "风",
        "機": "机",
        "臺": "台",
        "遙": "遥",
        "控": "控",
        "麥": "麦",
        "會": "会",
        "還": "还",
        "馬": "马",
        "達": "达",
        "貓": "猫",
        "龍": "龙",
        "裡": "里",
        "麼": "么",
        "與": "与",
        "為": "为",
        "啟": "启",
        "閉": "闭",
    }
)


@lru_cache(maxsize=1)
def _opencc_converter():
    if _OpenCC is None:
        return None
    return _OpenCC("t2s")


def to_simplified_chinese_text(text: str) -> str:
    normalized = str(text or "")
    if not normalized:
        return ""

    converter = _opencc_converter()
    if converter is not None:
        try:
            normalized = converter.convert(normalized)
        except Exception:
            pass

    return normalized.translate(_FALLBACK_TRADITIONAL_TO_SIMPLIFIED)
