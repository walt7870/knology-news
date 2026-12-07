#!/usr/bin/env python3
"""按当前解析规则重算已入库资讯的 published_ts / sort_at（可重复执行）。

修改时间解析或信源的 pubdate_tz 后运行一次，让旧数据与新规则一致：
    python scripts/renormalize_times.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from app.repositories.db import _normalize_published, get_conn, init_db  # noqa: E402
from app.rss_sources import RSS_FEEDS  # noqa: E402


def main() -> int:
    init_db()
    tz_by_source = {f["id"]: f.get("pubdate_tz") for f in RSS_FEEDS}
    changed = 0
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, url, source_id, published_at, published_ts, first_seen_at, sort_at FROM news"
        ).fetchall()
        for r in rows:
            ts = _normalize_published(r["published_at"], r["url"], tz_by_source.get(r["source_id"]))
            sort_at = ts or r["first_seen_at"]
            if (ts, sort_at) != (r["published_ts"], r["sort_at"]):
                conn.execute(
                    "UPDATE news SET published_ts = ?, sort_at = ? WHERE id = ?", (ts, sort_at, r["id"])
                )
                changed += 1
        conn.commit()
    print(f"rows: {len(rows)}, updated: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
