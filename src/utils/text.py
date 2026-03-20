"""
文本处理工具 — HTML 清洗、标题质量判断、关键词过滤。
"""

from __future__ import annotations

import re
from typing import Any


_HTML_ENTITIES = {
    "&nbsp;": " ",
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&quot;": '"',
    "&#39;": "'",
}

_HTML_TAG_KEYWORDS = {"p", "br", "strong", "http", "h2", "img"}
_NOISE_KEYWORDS = {"ai", "月", "日", "t", "amp", "nbsp", "36", "co"}

_LOW_SIGNAL_TITLE_PATTERNS = [
    r"8点1氪",
    r"promo codes?",
    r"discounts?",
    r"coupon",
    r"deals?",
    r"帮转",
    r"招人",
    r"招聘",
    r"内推",
    r"岗位",
    r"求职",
    r"简历",
]

_PLACEHOLDER_TITLES = {"image", "video", "tweet", "photo", "gif", "link", "file", "无标题", "untitled"}


def clean_html_tags(text: str) -> str:
    """清理 HTML 标签与实体。"""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    for entity, replacement in _HTML_ENTITIES.items():
        text = text.replace(entity, replacement)
    return re.sub(r"\s+", " ", text).strip()


def filter_keywords(keywords: list[Any], max_count: int = 10, min_len: int = 2) -> list:
    """过滤掉 HTML 残留标签关键词。支持 [(word, count), ...] 或 [word, ...] 两种格式。"""
    result = []
    for item in keywords:
        word = item[0] if isinstance(item, (tuple, list)) else item
        normalized = str(word).strip().lower()
        if normalized in _HTML_TAG_KEYWORDS or normalized in _NOISE_KEYWORDS:
            continue
        if len(str(word)) < min_len:
            continue
        if re.fullmatch(r"[0-9]+", normalized):
            continue
        if re.fullmatch(r"[a-z]", normalized):
            continue
        if re.fullmatch(r"[0-9年月日:/.-]+", normalized):
            continue
        result.append(item)
        if len(result) >= max_count:
            break
    return result


def has_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def is_mostly_english(text: str) -> bool:
    if not text:
        return False
    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin_chars = len(re.findall(r"[A-Za-z]", text))
    return latin_chars >= 12 and latin_chars > chinese_chars * 2


def is_low_signal_title(title: str) -> bool:
    title = (title or "").strip()
    if not title or len(title) < 5:
        return True
    if title.lower() in _PLACEHOLDER_TITLES:
        return True
    if title.count("；") >= 2 or title.count(";") >= 2:
        return True
    return any(re.search(p, title, flags=re.IGNORECASE) for p in _LOW_SIGNAL_TITLE_PATTERNS)


def strip_social_prefix(title: str) -> str:
    return re.sub(r"^(RT by @\w+:|R to @\w+:)\s*", "", title or "", flags=re.IGNORECASE)


def clean_tweet_text(text: str) -> str:
    """清洗推文文本：移除前缀、URL、多余空白。"""
    if not text:
        return ""
    for pattern in [r"^RT by @\w+:\s*", r"^R to @\w+:\s*", r"^@\w+\s+"]:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE)
    text = re.sub(
        r"(?:https?://)?(?:www\.)?(?:[^/\s]+\.)?nitter\.[a-z0-9.-]+/\S+",
        "", text, flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(?:https?://)?(?:www\.)?(?:mobile\.)?(?:twitter\.com|x\.com)/\S+",
        "", text, flags=re.IGNORECASE,
    )
    if text.endswith("..."):
        text = text[:-3]
    return re.sub(r"\s+", " ", text).strip()
