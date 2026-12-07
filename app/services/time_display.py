"""将各类时间字符串解析并格式化为 Asia/Shanghai（本地展示用）。"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

TZ_SHENZHEN = ZoneInfo("Asia/Shanghai")


_LOOSE_FORMATS = (
    "%Y-%m-%d %H:%M:%S %z",  # 36氪：2026-12-02 19:33:24  +0800（空白已折叠）
    "%Y-%m-%d %H:%M %z",
    "%Y/%m/%d %H:%M:%S %z",
    "%Y/%m/%d %H:%M:%S",
)


def parse_datetime_loose(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    s = " ".join(str(raw).split())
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
    for fmt in _LOOSE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ_SHENZHEN)
        return dt
    # RFC 2822 / RSS 常见格式
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        pass
    return None


_URL_DATE_RE = re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})/")


def date_from_url(url: str | None) -> datetime | None:
    """部分 feed（如美团技术团队）条目无 pubDate，但链接含 /YYYY/MM/DD/。"""
    m = _URL_DATE_RE.search(url or "")
    if not m:
        return None
    try:
        return datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=TZ_SHENZHEN)
    except ValueError:
        return None


def to_utc_iso(raw: str | None, wall_clock_tz: str | None = None) -> str | None:
    """解析任意常见时间字符串，返回可按字典序排序的 UTC ISO（YYYY-MM-DDTHH:MM:SSZ）。

    wall_clock_tz：忽略原串里的时区，把钟面时间按该时区解释（处理把本地时间错标为 GMT 的源）。
    """
    dt = parse_datetime_loose(raw)
    if dt is None:
        return None
    if wall_clock_tz:
        dt = dt.replace(tzinfo=ZoneInfo(wall_clock_tz))
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_shenzhen(raw: str | None) -> str | None:
    """转为 Asia/Shanghai，格式 YYYY-MM-DD HH:MM。"""
    dt = parse_datetime_loose(raw)
    if dt is None:
        return None
    return dt.astimezone(TZ_SHENZHEN).strftime("%Y-%m-%d %H:%M")


def enrich_news_item(row: dict) -> dict:
    out = dict(row)
    # 优先用规范化后的发布时间（已修正错标时区、URL 日期兜底），没有再用原始串
    out["published_at_display"] = format_shenzhen(out.pop("published_ts", None)) or format_shenzhen(
        row.get("published_at")
    )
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
