import logging
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

from app.config import (
    QBITAI_API_URL,
    QBITAI_RSS_URL,
    USER_AGENT,
)
from app.repositories.db import upsert_news
from app.rss_sources import RSS_FEEDS
from app.services.time_display import parse_datetime_loose

log = logging.getLogger(__name__)

RSS_TIMEOUT = (6, 18)


def _rss_headers(feed_url: str) -> dict[str, str]:
    """浏览器式请求头，降低部分站点对脚本/urllib 的 403（如量子位 CDN）。"""
    parsed = urlparse(feed_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return {
        "User-Agent": USER_AGENT,
        "Accept": (
            "application/rss+xml, application/atom+xml, application/xml, "
            "text/xml;q=0.9, */*;q=0.5"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate",
        "Cache-Control": "no-cache",
        "Referer": origin + "/",
    }


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    t = unescape(text).strip()
    return t or None


def _clean_html(text: str | None) -> str | None:
    if not text:
        return None
    return _clean(BeautifulSoup(text, "html.parser").get_text(" ", strip=True))


def _parse_published(entry) -> str | None:
    """优先保留源站原始时间串；本地解析不了时用 feedparser 已解析的 UTC 时间。"""
    for key in ("published", "updated", "created"):
        raw = getattr(entry, key, None)
        if raw and parse_datetime_loose(str(raw)) is not None:
            return str(raw)[:80]
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        st = getattr(entry, key, None)
        if st:
            return datetime(*st[:6], tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for key in ("published", "updated", "created"):
        raw = getattr(entry, key, None)
        if raw:
            return str(raw)[:80]
    return None


def _entry_link(entry) -> str | None:
    """兼容 RSS 2.0 / Atom；Discourse 等可能在 links 里给 alternate。"""
    link = getattr(entry, "link", None)
    if link:
        s = str(link).strip()
        if s:
            return s
    for L in getattr(entry, "links", None) or []:
        href = getattr(L, "href", None)
        if not href:
            continue
        rel = (getattr(L, "rel", None) or "alternate").lower()
        if rel in ("alternate", "self"):
            return str(href).strip()
    guid = getattr(entry, "id", None) or getattr(entry, "guid", None)
    if guid is not None:
        g = getattr(guid, "value", guid)
        if isinstance(g, str) and g.startswith("http"):
            return g.strip()
    return None


def _headers_for_url(url: str, *, accept: str | None = None) -> dict[str, str]:
    headers = _rss_headers(url)
    if accept:
        headers["Accept"] = accept
    return headers


def _fetch_feed_bytes(url: str) -> bytes | None:
    try:
        r = requests.get(url, headers=_headers_for_url(url), timeout=RSS_TIMEOUT)
    except requests.RequestException as e:
        log.warning("RSS 请求失败 %s: %s", url, e)
        return None
    if r.status_code != 200:
        log.warning("RSS 非 200 %s: HTTP %s", url, r.status_code)
        return None
    return r.content


def _fetch_json(url: str) -> object | None:
    try:
        r = requests.get(
            url,
            headers=_headers_for_url(url, accept="application/json,text/plain,*/*"),
            timeout=RSS_TIMEOUT,
        )
    except requests.RequestException as e:
        log.warning("JSON 请求失败 %s: %s", url, e)
        return None
    if r.status_code != 200:
        log.warning("JSON 非 200 %s: HTTP %s", url, r.status_code)
        return None
    try:
        return r.json()
    except ValueError as e:
        log.warning("JSON 解析失败 %s: %s", url, e)
        return None


def fetch_feed(
    url: str,
    max_items: int = 30,
    *,
    alt_urls: list[str] | None = None,
) -> list[tuple[str, str, str | None, str | None]]:
    """拉取 RSS/Atom，返回 (title, link, summary, published) 列表。"""
    urls = [url]
    if alt_urls:
        for u in alt_urls:
            if u and u not in urls:
                urls.append(u)

    for u in urls:
        content = _fetch_feed_bytes(u)
        if not content:
            continue
        parsed = feedparser.parse(content)
        if getattr(parsed, "bozo", False) and not parsed.entries:
            log.warning("RSS 解析异常 %s: %s", u, getattr(parsed, "bozo_exception", ""))
            continue

        out: list[tuple[str, str, str | None, str | None]] = []
        for entry in parsed.entries[:max_items]:
            title = _clean(getattr(entry, "title", None))
            link = _entry_link(entry)
            if not title or not link:
                continue
            summary = _clean(
                getattr(entry, "summary", None) or getattr(entry, "description", None)
            )
            out.append((title, link, summary, _parse_published(entry)))
        if out:
            return out
        log.warning("RSS 无有效条目，尝试备用地址: %s", u)

    log.warning("RSS 全部 URL 无有效条目: %s", urls)
    return []


def fetch_qbitai_posts(max_items: int = 30) -> list[tuple[str, str, str | None, str | None]]:
    """量子位 RSS 被 CDN 拦截时，使用 WordPress REST API。"""
    if not QBITAI_API_URL:
        return []
    url = (
        QBITAI_API_URL
        + ("&" if "?" in QBITAI_API_URL else "?")
        + f"per_page={max_items}&_fields=link,title,excerpt,date_gmt"
    )
    data = _fetch_json(url)
    if not isinstance(data, list):
        return []
    out: list[tuple[str, str, str | None, str | None]] = []
    for item in data[:max_items]:
        if not isinstance(item, dict):
            continue
        title_obj = item.get("title") if isinstance(item.get("title"), dict) else {}
        excerpt_obj = item.get("excerpt") if isinstance(item.get("excerpt"), dict) else {}
        title = _clean_html(title_obj.get("rendered"))
        link = _clean(item.get("link"))
        if not title or not link:
            continue
        summary = _clean_html(excerpt_obj.get("rendered"))
        published = _clean(item.get("date_gmt"))
        if published and "T" in published and not published.endswith("Z"):
            published += "Z"
        out.append((title, link, summary, published))
    return out


def _merge_rows(
    primary: list[tuple[str, str, str | None, str | None]],
    secondary: list[tuple[str, str, str | None, str | None]],
    max_items: int,
) -> list[tuple[str, str, str | None, str | None]]:
    seen: set[str] = set()
    out: list[tuple[str, str, str | None, str | None]] = []
    for row in [*primary, *secondary]:
        url = row[1]
        if url in seen:
            continue
        seen.add(url)
        out.append(row)
        if len(out) >= max_items:
            break
    return out


def run_rss_feeds() -> dict[str, int]:
    """按 rss_sources.RSS_FEEDS 全量抓取并入库。"""
    counts: dict[str, int] = {}
    for feed in RSS_FEEDS:
        fid = feed["id"]
        region = feed["region"]
        label = feed["label"]
        url = feed["url"]
        mx = int(feed.get("max_items", 30))
        alts = list(feed.get("alt_urls") or [])
        if fid == "qbitai" and QBITAI_RSS_URL:
            alts = [url] + [u for u in alts if u != QBITAI_RSS_URL]
            url = QBITAI_RSS_URL
        key = f"{region}:{fid}"
        try:
            rows = fetch_feed(url, max_items=mx, alt_urls=alts)
            if fid == "qbitai" and len(rows) < mx:
                log.info("量子位 RSS 条目不足或不可用，尝试 WordPress REST API 补齐")
                rows = _merge_rows(rows, fetch_qbitai_posts(mx), mx)
            n = 0
            for title, link, summary, published in rows:
                upsert_news(
                    title,
                    link,
                    summary,
                    label,
                    published,
                    region=region,
                    source_id=fid,
                    pubdate_tz=feed.get("pubdate_tz"),
                )
                n += 1
            counts[key] = n
        except Exception as e:
            log.exception("RSS failed %s %s: %s", fid, url, e)
            counts[key] = 0
    return counts
