"""
日期处理工具。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from dateutil import parser as date_parser


def parse_datetime(value: str | datetime | None) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = date_parser.parse(str(value))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def format_date(value: str | datetime | None) -> str:
    dt = parse_datetime(value)
    if not dt:
        return datetime.now().strftime("%Y年%m月%d日")
    return dt.strftime("%Y年%m月%d日")
