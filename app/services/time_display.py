"""将各类时间字符串解析并格式化为 Asia/Shanghai（本地展示用）。"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

TZ_SHENZHEN = ZoneInfo("Asia/Shanghai")


def parse_datetime_loose(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # ISO 8601（含 Z、含偏移）
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        pass
    # RFC 2822 / RSS 常见格式
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        pass
    return None


def format_shenzhen(raw: str | None) -> str | None:
    """转为 Asia/Shanghai，格式 YYYY-MM-DD HH:MM。"""
    dt = parse_datetime_loose(raw)
    if dt is None:
        return None
    return dt.astimezone(TZ_SHENZHEN).strftime("%Y-%m-%d %H:%M")


def enrich_news_item(row: dict) -> dict:
    out = dict(row)
    out["published_at_display"] = format_shenzhen(row.get("published_at"))
    out["fetched_at_display"] = format_shenzhen(row.get("fetched_at"))
    return out


def enrich_github_item(row: dict) -> dict:
    out = dict(row)
    out["batch_id_display"] = format_shenzhen(
        row.get("fetched_at") or row.get("batch_id")
    )
    return out


def enrich_stats(payload: dict) -> dict:
    out = dict(payload)
    out["latest_github_batch_display"] = format_shenzhen(
        payload.get("latest_github_batch")
    )
    return out
