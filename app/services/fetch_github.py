import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from app.config import (
    GITHUB_TOKEN,
    GITHUB_TOP_N,
    GITHUB_TRENDING_BASE,
    USER_AGENT,
)
from app.repositories.db import insert_github_batch

log = logging.getLogger(__name__)

# 连续请求 trending / API 易触发 429，各请求间隔（秒）
TRENDING_REQUEST_GAP = 2.5
SEARCH_REQUEST_GAP = 1.5
TRENDING_MAX_ATTEMPTS = 4

# GitHub 官方 trending 仅支持 since=daily|weekly|monthly
TRENDING_SINCE = {
    "daily": "daily",
    "weekly": "weekly",
    "monthly": "monthly",
}

SEARCH_CREATED_DAYS = {
    "quarterly": 90,
    "yearly": 365,
}


def _trending_headers() -> dict[str, str]:
    h = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _repo_href_from_article(art) -> str | None:
    """兼容 class 微调：优先 h2 内链，否则首个 /owner/repo 形态链接。"""
    a = art.select_one("h2.h3 a[href^='/'], h2 a[href^='/']")
    if a and a.get("href"):
        href = a["href"].strip()
        if href.startswith("/") and href.count("/") == 2:
            return href
    for a in art.select("a[href^='/']"):
        href = (a.get("href") or "").strip()
        if href.startswith("/") and href.count("/") == 2 and not href.startswith("//"):
            parts = href.strip("/").split("/")
            if len(parts) == 2 and parts[0] and parts[1] and "." not in parts[0]:
                return href
    return None


def _stars_line_from_article(art) -> str | None:
    """日/周/月榜文案不同：today / this week / this month 等。"""
    for span in art.select("span.float-sm-right, span.d-inline-block.float-sm-right, span"):
        t = span.get_text(" ", strip=True)
        if not t or "star" not in t.lower():
            continue
        tl = t.lower()
        if any(
            k in tl
            for k in ("today", "this week", "this month", "stars", "star ", "star,")
        ):
            return t
    return None


def fetch_github_trending_top(url: str, limit: int = GITHUB_TOP_N) -> list[dict]:
    """每次独立 GET，避免 Session 连接复用触发限流；失败重试。"""
    headers = _trending_headers()
    last_len = 0
    for attempt in range(TRENDING_MAX_ATTEMPTS):
        if attempt:
            wait = min(8, 2**attempt)
            log.info("trending 重试 %s (%ss 后) %s", attempt + 1, wait, url)
            time.sleep(wait)
        try:
            r = requests.get(
                url,
                headers=headers,
                timeout=60,
            )
            last_len = len(r.text or "")
            if r.status_code == 429:
                ra = int(r.headers.get("Retry-After", "6"))
                log.warning("trending 429，等待 %ss 后重试 %s", ra, url)
                time.sleep(ra + 1)
                continue
            r.raise_for_status()
        except requests.RequestException as e:
            log.warning("trending 请求失败 %s: %s", url, e)
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        articles = soup.select("article.Box-row")
        if not articles:
            log.warning(
                "trending 未解析到 article.Box-row %s attempt=%s html_len=%s",
                url,
                attempt + 1,
                last_len,
            )
            continue

        out: list[dict] = []
        for art in articles[: limit + 8]:
            href = _repo_href_from_article(art)
            if not href:
                continue
            h2 = art.select_one("h2.h3 a[href^='/'], h2 a[href^='/']")
            repo_name = (
                h2.get_text(" ", strip=True) if h2 else href.strip("/").replace("/", " / ")
            )
            repo_name = " ".join(repo_name.split())
            url_full = urljoin("https://github.com", href)
            desc_el = art.select_one("p.color-fg-muted, p.col-9")
            description = desc_el.get_text(" ", strip=True) if desc_el else None
            lang_el = art.select_one('[itemprop="programmingLanguage"]')
            language = lang_el.get_text(strip=True) if lang_el else None
            stars_today = _stars_line_from_article(art)
            out.append(
                {
                    "rank": len(out) + 1,
                    "repo_name": repo_name,
                    "url": url_full,
                    "description": description,
                    "language": language,
                    "stars_today": stars_today,
                }
            )
            if len(out) >= limit:
                break

        if out:
            return out
        log.warning("trending 有 %s 个 article 但未解析出仓库 %s", len(articles), url)

    return []


def fetch_github_search_new_repos(days: int, limit: int = GITHUB_TOP_N) -> list[dict]:
    """近 N 天内创建的仓库，按总星标降序。"""
    now = datetime.now(timezone.utc)
    cutoff_dt = now - timedelta(days=days)
    cutoff = cutoff_dt.date().isoformat()
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    def run_query(q: str) -> list[dict]:
        params = {
            "q": q,
            "sort": "stars",
            "order": "desc",
            "per_page": min(max(limit, 1), 30),
        }
        r = requests.get(
            "https://api.github.com/search/repositories",
            params=params,
            headers=headers,
            timeout=60,
        )
        if r.status_code == 429:
            ra = int(r.headers.get("Retry-After", "10"))
            log.warning("GitHub search 429，等待 %ss", ra)
            time.sleep(ra + 1)
            r = requests.get(
                "https://api.github.com/search/repositories",
                params=params,
                headers=headers,
                timeout=60,
            )
        if r.status_code != 200:
            log.warning(
                "GitHub search HTTP %s q=%r body=%s",
                r.status_code,
                q,
                (r.text or "")[:300],
            )
            return []
        data = r.json()
        items = data.get("items") or []
        out: list[dict] = []
        for it in items[:limit]:
            html_url = (it.get("html_url") or "").strip()
            if not html_url:
                continue
            full = (it.get("full_name") or "").strip()
            repo_name = full.replace("/", " / ") if full else html_url
            stars = it.get("stargazers_count")
            stars_s = f"★ {stars:,}" if isinstance(stars, int) else None
            out.append(
                {
                    "rank": len(out) + 1,
                    "repo_name": repo_name,
                    "url": html_url,
                    "description": it.get("description"),
                    "language": it.get("language"),
                    "stars_today": stars_s,
                }
            )
        return out

    primary_q = f"created:>{cutoff}"
    out = run_query(primary_q)
    if out:
        return out

    # 日期查询无结果时（如系统时间异常、或 API 限制），降级为高热仓库
    log.warning(
        "GitHub search created:> 无结果 (days=%s cutoff=%s)，降级 stars:>2000",
        days,
        cutoff,
    )
    return run_query("stars:>2000")


def run_github_trending() -> dict[str, dict[str, int | str]]:
    result: dict[str, dict[str, int | str]] = {}
    first_html = True

    for period, since in TRENDING_SINCE.items():
        if not first_html:
            time.sleep(TRENDING_REQUEST_GAP)
        first_html = False
        url = f"{GITHUB_TRENDING_BASE}?since={since}"
        try:
            items = fetch_github_trending_top(url)
            if items:
                insert_github_batch(items, period=period)
                result[period] = {"inserted": len(items)}
            else:
                result[period] = {"inserted": 0, "error": "empty_parse"}
        except Exception as e:
            log.exception("GitHub trending %s failed: %s", period, e)
            result[period] = {"inserted": 0, "error": str(e)}

    first_search = True
    for period, days in SEARCH_CREATED_DAYS.items():
        if not first_search:
            time.sleep(SEARCH_REQUEST_GAP)
        first_search = False
        try:
            items = fetch_github_search_new_repos(days)
            if items:
                insert_github_batch(items, period=period)
                result[period] = {"inserted": len(items)}
            else:
                result[period] = {"inserted": 0, "error": "empty_search"}
        except Exception as e:
            log.exception("GitHub search %s failed: %s", period, e)
            result[period] = {"inserted": 0, "error": str(e)}

    return result
