#!/usr/bin/env python3
"""CLI: fetch RSS + GitHub trending, prune data older than RETENTION_DAYS. Use with cron."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from dotenv import load_dotenv

load_dotenv()

from app.config import DB_PATH
from app.repositories.db import init_db, prune_old_rows, stats
from app.services.fetch_github import run_github_trending
from app.services.digest import maybe_send_digest
from app.services.fetch_rss import run_rss_feeds
from app.services.repo_guide import run_repo_guides

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("update_data")


def _print_rss_counts(counts: dict[str, int]) -> None:
    dom = sorted((k, v) for k, v in counts.items() if k.startswith("domestic:"))
    intl = sorted((k, v) for k, v in counts.items() if k.startswith("international:"))
    log.info("【国内信源】")
    td = 0
    for k, n in dom:
        name = k.split(":", 1)[1]
        log.info("  · %s → %s 条", name, n)
        td += n
    log.info("  小计: %s 条", td)
    log.info("【国际信源】")
    ti = 0
    for k, n in intl:
        name = k.split(":", 1)[1]
        log.info("  · %s → %s 条", name, n)
        ti += n
    log.info("  小计: %s 条", ti)


def _guides_and_digest(out: dict) -> None:
    """生成新上榜仓库的中文解读，再按时段推送飞书日报；任一步失败都不影响抓取结果。"""
    log.info("---------- 仓库用法解读 ----------")
    try:
        out["guides"] = run_repo_guides()
        log.info("  %s", out["guides"])
    except Exception as e:  # noqa: BLE001
        log.exception("仓库解读失败: %s", e)
        out["guides"] = {"error": str(e)}
    log.info("---------- 飞书日报 ----------")
    try:
        out["digest"] = maybe_send_digest()
        log.info("  %s", out["digest"])
    except Exception as e:  # noqa: BLE001
        log.exception("飞书日报推送失败: %s", e)
        out["digest"] = {"error": str(e)}


def run_all() -> dict:
    log.info("======== 开始更新 ========")
    log.info("数据库路径: %s", DB_PATH)
    init_db()
    log.info("数据库表已就绪")

    out: dict = {}

    log.info("---------- RSS（信源清单 app/rss_sources.py）----------")
    out["rss_feeds"] = run_rss_feeds()
    _print_rss_counts(out["rss_feeds"])

    log.info("---------- GitHub 趋势（日/周/月/季/年）----------")
    out["github"] = run_github_trending()
    for name, g in sorted(out["github"].items()):
        n = g.get("inserted", 0)
        err = g.get("error")
        if err:
            log.warning("  · %s → %s 条（异常: %s）", name, n, err)
        else:
            log.info("  · %s → %s 条", name, n)

    _guides_and_digest(out)

    log.info("---------- 清理超过保留期的数据 ----------")
    out["prune"] = prune_old_rows()
    pr = out["prune"]
    log.info("  删除过期资讯: %s 条", pr.get("news_deleted", 0))
    log.info("  删除过期 GitHub 快照: %s 行", pr.get("github_deleted", 0))

    out["stats_after"] = stats()
    st = out["stats_after"]
    log.info("---------- 当前库内统计 ----------")
    log.info("  资讯总条数: %s", st.get("news_count"))
    log.info("  GitHub 表行数: %s", st.get("github_rows"))
    log.info("  最新榜单批次(UTC 存库): %s", st.get("latest_github_batch"))
    log.info("  保留天数: %s", st.get("retention_days"))
    log.info("======== 更新结束 ========")

    return out


def main() -> int:
    p = argparse.ArgumentParser(description="Update tech/AI news and GitHub trending in SQLite.")
    p.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable summary to stdout",
    )
    p.add_argument(
        "--github-only",
        action="store_true",
    )
    p.add_argument(
        "--news-only",
        action="store_true",
    )
    args = p.parse_args()
    init_db()
    result: dict = {}
    try:
        if args.github_only:
            log.info("======== 仅更新 GitHub 趋势（多周期）========")
            result["github"] = run_github_trending()
            for name, g in sorted(result["github"].items()):
                log.info("  · %s → %s 条", name, g.get("inserted", 0))
                if g.get("error"):
                    log.warning("    异常: %s", g["error"])
            _guides_and_digest(result)
        elif args.news_only:
            log.info("======== 仅更新 RSS 资讯 ========")
            result["rss_feeds"] = run_rss_feeds()
            _print_rss_counts(result["rss_feeds"])
        else:
            result = run_all()
        result.setdefault("prune", prune_old_rows())
        if args.json:
            if "stats_after" not in result:
                result["stats_after"] = stats()
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as e:
        log.exception("更新失败: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
