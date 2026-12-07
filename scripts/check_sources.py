"""Read-only source diagnostics; does not write to the news database."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] if __file__ != "<stdin>" else Path.cwd()))

import feedparser
import requests
from bs4 import BeautifulSoup

from app.rss_sources import RSS_FEEDS
from app.services.fetch_rss import _entry_link, _rss_headers


def check_url(url, timeout, kind="rss"):
    result = {"url": url}
    try:
        response = requests.get(url, headers=_rss_headers(url), timeout=(6, timeout))
        result.update(status=response.status_code, final_url=response.url)
        if response.status_code != 200:
            return result
        if kind == "rss":
            feed = feedparser.parse(response.content)
            result["entries"] = sum(
                bool(entry.get("title") and _entry_link(entry)) for entry in feed.entries
            )
            if not result["entries"]:
                result["content_type"] = response.headers.get("Content-Type", "")
                result["error"] = str(feed.get("bozo_exception", "empty feed"))[:160]
        elif kind == "trending":
            result["entries"] = len(BeautifulSoup(response.text, "html.parser").select("article.Box-row h2 a"))
        else:
            data = response.json()
            result["entries"] = len(data.get("items", [])) if isinstance(data, dict) else len(data)
    except (requests.RequestException, ValueError) as exc:
        result["error"] = str(exc)[:220]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=18)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--only", nargs="*", help="Source IDs to check")
    args = parser.parse_args()
    targets = [(feed["id"], feed["url"], "rss") for feed in RSS_FEEDS if not args.only or feed["id"] in args.only]
    if not args.only:
        targets += [("github_" + period, "https://github.com/trending?since=" + period, "trending") for period in ("daily", "weekly", "monthly")]
        targets.append(("github_search", "https://api.github.com/search/repositories?q=stars%3A%3E2000&per_page=10", "json"))
    def check(target):
        source_id, url, kind = target
        return {"id": source_id, **check_url(url, args.timeout, kind)}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for result in pool.map(check, targets):
            print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
