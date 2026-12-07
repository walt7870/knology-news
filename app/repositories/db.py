import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Generator

from app.config import DB_PATH, RETENTION_DAYS
from app.services.time_display import date_from_url, to_utc_iso

# 发布时间晚于「当前时间 + 该值」视为源站时间错误（时区错标、定时发布），改用首次入库时间排序。
FUTURE_TOLERANCE = timedelta(minutes=10)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r[1] for r in rows}


def _migrate_news(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "news")
    if "region" not in cols:
        conn.execute("ALTER TABLE news ADD COLUMN region TEXT")
    if "source_id" not in cols:
        conn.execute("ALTER TABLE news ADD COLUMN source_id TEXT")
    conn.execute(
        """
        UPDATE news SET region = CASE
            WHEN category IN ('cn', 'comm') THEN 'domestic'
            WHEN category IN ('ai', 'tech') THEN 'international'
            ELSE COALESCE(region, 'international')
        END
        WHERE region IS NULL OR region = ''
        """
    )
    conn.execute(
        """
        UPDATE news SET source_id = 'legacy'
        WHERE source_id IS NULL OR source_id = ''
        """
    )
    # 排序字段：published_ts 为规范化 UTC 发布时间，first_seen_at 为首次入库时间
    # （重复抓取不再刷新），sort_at = COALESCE(published_ts, first_seen_at)。
    for col in ("published_ts", "first_seen_at", "sort_at"):
        if col not in cols:
            conn.execute(f"ALTER TABLE news ADD COLUMN {col} TEXT")
    pending = conn.execute(
        "SELECT id, url, published_at, fetched_at FROM news WHERE sort_at IS NULL"
    ).fetchall()
    for row_id, url, published_at, fetched_at in pending:
        first_seen = fetched_at or _utc_now()
        published_ts = _normalize_published(published_at, url)
        conn.execute(
            "UPDATE news SET published_ts = ?, first_seen_at = ?, sort_at = ? WHERE id = ?",
            (published_ts, first_seen, published_ts or first_seen, row_id),
        )


def _normalize_published(
    raw: str | None, url: str | None = None, wall_clock_tz: str | None = None
) -> str | None:
    ts = to_utc_iso(raw, wall_clock_tz)
    if ts is None:
        dt = date_from_url(url)
        if dt is None:
            return None
        ts = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    limit = (datetime.now(timezone.utc) + FUTURE_TOLERANCE).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None if ts > limit else ts


def _migrate_github_trending(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "github_trending")
    if "period" not in cols:
        conn.execute("ALTER TABLE github_trending ADD COLUMN period TEXT DEFAULT 'daily'")
    if "fetched_at" not in cols:
        conn.execute("ALTER TABLE github_trending ADD COLUMN fetched_at TEXT")
    conn.execute(
        """
        UPDATE github_trending SET fetched_at = batch_id
        WHERE (fetched_at IS NULL OR fetched_at = '')
          AND batch_id IS NOT NULL AND batch_id != ''
        """
    )
    conn.execute(
        """
        UPDATE github_trending SET period = 'daily'
        WHERE period IS NULL OR period = ''
        """
    )


def _init_auth_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_login_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_users_username ON users (username);

        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_user_sessions_token_hash ON user_sessions (token_hash);
        CREATE INDEX IF NOT EXISTS idx_user_sessions_expires ON user_sessions (expires_at);
        """
    )


def _init_guide_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS repo_guides (
            repo TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            guide TEXT,
            model TEXT,
            created_at TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            pushed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS digest_log (
            day TEXT PRIMARY KEY,
            sent_at TEXT NOT NULL,
            repos INTEGER NOT NULL DEFAULT 0
        );
        """
    )


def init_db() -> None:
    DATA_DIR = DB_PATH.parent
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS news (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                summary TEXT,
                category TEXT NOT NULL,
                source TEXT,
                published_at TEXT,
                fetched_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_news_category_fetched
                ON news (category, fetched_at DESC);
            CREATE INDEX IF NOT EXISTS idx_news_fetched ON news (fetched_at);

            CREATE TABLE IF NOT EXISTS github_trending (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rank INTEGER NOT NULL,
                repo_name TEXT NOT NULL,
                url TEXT NOT NULL,
                description TEXT,
                language TEXT,
                stars_today TEXT,
                batch_id TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_gh_batch ON github_trending (batch_id DESC);
            """
        )
        _migrate_news(conn)
        _migrate_github_trending(conn)
        _init_auth_tables(conn)
        _init_guide_tables(conn)
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_region_source_fetched
            ON news (region, source_id, fetched_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_region_fetched_id
            ON news (region, fetched_at DESC, id DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_region_sort
            ON news (region, sort_at DESC, id DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_region_source_sort
            ON news (region, source_id, sort_at DESC, id DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_gh_period_fetched
            ON github_trending (period, fetched_at DESC)
            """
        )
        conn.commit()


@contextmanager
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def prune_old_rows() -> dict[str, int]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    cutoff_s = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_conn() as conn:
        c1 = conn.execute("DELETE FROM news WHERE fetched_at < ?", (cutoff_s,)).rowcount
        c2 = conn.execute(
            "DELETE FROM github_trending WHERE fetched_at < ?", (cutoff_s,)
        ).rowcount
        conn.commit()
    return {"news_deleted": c1, "github_deleted": c2}


def upsert_news(
    title: str,
    url: str,
    summary: str | None,
    source_label: str | None,
    published_at: str | None,
    *,
    region: str,
    source_id: str,
    pubdate_tz: str | None = None,
) -> bool:
    """category 列写入 region，兼容旧索引；展示用 source、source_id。

    fetched_at 表示最近一次仍在 RSS 中出现（保留期据此清理）；
    first_seen_at 只在首次入库时写入；列表按 sort_at（发布时间，缺失时用首次入库时间）排序。
    """
    fetched = _utc_now()
    published_ts = _normalize_published(published_at, url, pubdate_tz)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO news (title, url, summary, category, source, published_at, fetched_at,
                              region, source_id, published_ts, first_seen_at, sort_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                title = excluded.title,
                summary = COALESCE(excluded.summary, news.summary),
                source = excluded.source,
                published_at = COALESCE(excluded.published_at, news.published_at),
                published_ts = COALESCE(excluded.published_ts, news.published_ts),
                sort_at = COALESCE(excluded.published_ts, news.published_ts, news.first_seen_at),
                fetched_at = excluded.fetched_at,
                region = excluded.region,
                source_id = excluded.source_id,
                category = excluded.category
            """,
            (
                title,
                url,
                summary,
                region,
                source_label,
                published_at,
                fetched,
                region,
                source_id,
                published_ts,
                fetched,
                published_ts or fetched,
            ),
        )
        conn.commit()
        return cur.rowcount > 0


def insert_github_batch(
    items: list[dict[str, Any]],
    period: str,
    fetched_at: str | None = None,
) -> None:
    ts = fetched_at or _utc_now()
    with get_conn() as conn:
        for row in items:
            conn.execute(
                """
                INSERT INTO github_trending
                (rank, repo_name, url, description, language, stars_today, batch_id, period, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["rank"],
                    row["repo_name"],
                    row["url"],
                    row.get("description"),
                    row.get("language"),
                    row.get("stars_today"),
                    ts,
                    period,
                    ts,
                ),
            )
        conn.commit()


def latest_github_fetched_at(period: str = "daily") -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(fetched_at) AS m FROM github_trending WHERE period = ?",
            (period,),
        ).fetchone()
        return row["m"] if row and row["m"] else None


def fetch_news_rows(
    region: str | None,
    limit: int = 200,
    source_id: str | None = None,
) -> list[dict[str, Any]]:
    """
    region: domestic | international | None（全部资讯，不推荐用于新 UI）
    source_id: 可选，筛选单信源
    """
    with get_conn() as conn:
        if region and source_id:
            rows = conn.execute(
                """
                SELECT title, url, summary, category, source, published_at, fetched_at,
                       region, source_id
                FROM news
                WHERE region = ? AND source_id = ?
                ORDER BY sort_at DESC, id DESC
                LIMIT ?
                """,
                (region, source_id, limit),
            ).fetchall()
        elif region:
            rows = conn.execute(
                """
                SELECT title, url, summary, category, source, published_at, fetched_at,
                       region, source_id
                FROM news
                WHERE region = ?
                ORDER BY sort_at DESC, id DESC
                LIMIT ?
                """,
                (region, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT title, url, summary, category, source, published_at, fetched_at,
                       region, source_id
                FROM news
                ORDER BY sort_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


def fetch_news_page(
    region: str,
    page: int = 1,
    page_size: int = 36,
    source_id: str | None = None,
    allowed_source_ids: list[str] | None = None,
) -> dict[str, Any]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    offset = (page - 1) * page_size
    where = ["region = ?"]
    params: list[Any] = [region]
    if source_id:
        where.append("source_id = ?")
        params.append(source_id)
    elif allowed_source_ids is not None:
        if not allowed_source_ids:
            return {
                "items": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "has_more": False,
            }
        placeholders = ", ".join("?" for _ in allowed_source_ids)
        where.append(f"source_id IN ({placeholders})")
        params.extend(allowed_source_ids)
    where_sql = " AND ".join(where)

    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM news WHERE {where_sql}",
            params,
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT id, title, url, category, source, published_at, published_ts, fetched_at,
                   region, source_id
            FROM news
            WHERE {where_sql}
            ORDER BY sort_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": offset + len(rows) < total,
    }


def fetch_github_rows(period: str = "daily") -> list[dict[str, Any]]:
    with get_conn() as conn:
        sub = conn.execute(
            "SELECT MAX(fetched_at) AS m FROM github_trending WHERE period = ?",
            (period,),
        ).fetchone()
        mx = sub["m"] if sub else None
        if not mx:
            return []
        rows = conn.execute(
            """
            SELECT rank, repo_name, url, description, language, stars_today,
                   batch_id, period, fetched_at
            FROM github_trending
            WHERE period = ? AND fetched_at = ?
            ORDER BY rank ASC
            """,
            (period, mx),
        ).fetchall()
    return [dict(r) for r in rows]


def create_user(username: str, password_hash: str) -> dict[str, Any]:
    now = _utc_now()
    with get_conn() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO users (username, password_hash, created_at)
                VALUES (?, ?, ?)
                """,
                (username, password_hash, now),
            )
            conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError("username exists") from e
        row = conn.execute(
            "SELECT id, username, created_at, last_login_at FROM users WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    return dict(row)


def find_user_by_username(username: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, username, password_hash, created_at, last_login_at
            FROM users
            WHERE username = ?
            """,
            (username,),
        ).fetchone()
    return dict(row) if row else None


def mark_user_login(user_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?",
            (_utc_now(), user_id),
        )
        conn.commit()


def create_user_session(user_id: int, token_hash: str, expires_at: str) -> None:
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO user_sessions (user_id, token_hash, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, token_hash, now, expires_at),
        )
        conn.commit()


def fetch_user_by_session(token_hash: str) -> dict[str, Any] | None:
    now = _utc_now()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.created_at, u.last_login_at, s.expires_at
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (token_hash, now),
        ).fetchone()
    return dict(row) if row else None


def delete_user_session(token_hash: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (token_hash,))
        conn.commit()


def prune_expired_sessions() -> int:
    now = _utc_now()
    with get_conn() as conn:
        n = conn.execute(
            "DELETE FROM user_sessions WHERE expires_at <= ?",
            (now,),
        ).rowcount
        conn.commit()
    return n


def stats() -> dict[str, Any]:
    with get_conn() as conn:
        n_news = conn.execute("SELECT COUNT(*) AS c FROM news").fetchone()["c"]
        n_gh = conn.execute("SELECT COUNT(*) AS c FROM github_trending").fetchone()["c"]
        last_gh = latest_github_fetched_at("daily")
    return {
        "news_count": n_news,
        "github_rows": n_gh,
        "latest_github_batch": last_gh,
        "retention_days": RETENTION_DAYS,
    }


# ---------- 仓库解读与每日摘要 ----------


def get_repo_guide_states(repos: list[str]) -> dict[str, dict[str, Any]]:
    if not repos:
        return {}
    marks = ",".join("?" * len(repos))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT repo, guide IS NOT NULL AS has_guide, attempts, pushed_at FROM repo_guides WHERE repo IN ({marks})",
            repos,
        ).fetchall()
    return {r["repo"]: dict(r) for r in rows}


def get_repo_guides(repos: list[str]) -> dict[str, dict[str, Any]]:
    if not repos:
        return {}
    marks = ",".join("?" * len(repos))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT repo, guide, created_at, pushed_at FROM repo_guides WHERE guide IS NOT NULL AND repo IN ({marks})",
            repos,
        ).fetchall()
    out = {}
    for r in rows:
        try:
            g = json.loads(r["guide"])
        except (TypeError, ValueError):
            continue
        g["generated_at"] = r["created_at"]
        g["pushed_at"] = r["pushed_at"]
        out[r["repo"]] = g
    return out


def save_repo_guide(repo: str, url: str, guide: dict, model: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO repo_guides (repo, url, guide, model, created_at, attempts, last_error)
            VALUES (?, ?, ?, ?, ?, 1, NULL)
            ON CONFLICT(repo) DO UPDATE SET
                url = excluded.url, guide = excluded.guide, model = excluded.model,
                created_at = excluded.created_at, attempts = repo_guides.attempts + 1, last_error = NULL
            """,
            (repo, url, json.dumps(guide, ensure_ascii=False), model, _utc_now()),
        )
        conn.commit()


def save_repo_guide_error(repo: str, url: str, error: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO repo_guides (repo, url, attempts, last_error) VALUES (?, ?, 1, ?)
            ON CONFLICT(repo) DO UPDATE SET attempts = repo_guides.attempts + 1, last_error = excluded.last_error
            """,
            (repo, url, error),
        )
        conn.commit()


def mark_repos_pushed(repos: list[str]) -> None:
    if not repos:
        return
    now = _utc_now()
    with get_conn() as conn:
        # 还没有解读的仓库也要记下已推送，否则月榜会天天重复
        conn.executemany(
            """
            INSERT INTO repo_guides (repo, url, pushed_at) VALUES (?, ?, ?)
            ON CONFLICT(repo) DO UPDATE SET pushed_at = COALESCE(repo_guides.pushed_at, excluded.pushed_at)
            """,
            [(r, "https://github.com/" + r, now) for r in repos],
        )
        conn.commit()


def digest_sent(day: str) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM digest_log WHERE day = ?", (day,)).fetchone() is not None


def record_digest(day: str, repos: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO digest_log (day, sent_at, repos) VALUES (?, ?, ?)",
            (day, _utc_now(), repos),
        )
        conn.commit()
