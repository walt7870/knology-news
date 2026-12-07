import os
import tempfile
import unittest
from importlib import reload
from pathlib import Path

from app.services.time_display import format_shenzhen, to_utc_iso


class TimeParsingTests(unittest.TestCase):
    def test_36kr_double_space_offset(self):
        self.assertEqual(to_utc_iso("2026-12-02 19:33:24  +0800"), "2026-12-02T11:33:24Z")

    def test_rfc2822(self):
        self.assertEqual(to_utc_iso("Wed, 02 Dec 2026 19:14:28 +0800"), "2026-12-02T11:14:28Z")

    def test_iso_z(self):
        self.assertEqual(to_utc_iso("2026-12-06T23:01:26Z"), "2026-12-06T23:01:26Z")

    def test_missing(self):
        self.assertIsNone(to_utc_iso(None))
        self.assertIsNone(to_utc_iso("not a date"))

    def test_mislabeled_gmt_reinterpreted_as_local(self):
        self.assertEqual(to_utc_iso("Mon, 07 Dec 2026 10:00:00 GMT", "Asia/Shanghai"), "2026-12-07T02:00:00Z")

    def test_display_is_shanghai(self):
        self.assertEqual(format_shenzhen("2026-12-02 19:33:24  +0800"), "2026-12-02 19:33")


class NewsOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self.tmp.name
        import app.config
        import app.repositories.db as db

        reload(app.config)
        self.db = reload(db)
        self.assertEqual(self.db.DB_PATH, Path(self.tmp.name) / "data.db")
        self.db.init_db()

    def tearDown(self):
        os.environ.pop("DATA_DIR", None)
        self.tmp.cleanup()

    def _add(self, url, published, source_id="a"):
        self.db.upsert_news(url, url, None, source_id, published, region="domestic", source_id=source_id)

    def test_orders_by_publish_time_across_sources_and_formats(self):
        self._add("https://x/old", "Wed, 02 Dec 2026 19:14:28 +0800", "a")
        self._add("https://x/new", "2026-12-03 09:00:00  +0800", "b")
        self._add("https://x/mid", "Thu, 03 Dec 2026 08:00:00 +0800", "c")
        # 旧文章再次被抓到（fetched_at 刷新），不应跳到最前
        self._add("https://x/old", "Wed, 02 Dec 2026 19:14:28 +0800", "a")
        page = self.db.fetch_news_page("domestic", 1, 10)
        self.assertEqual([r["url"] for r in page["items"]], ["https://x/new", "https://x/mid", "https://x/old"])

    def test_undated_item_uses_date_in_url(self):
        self._add("https://tech.meituan.com/2026/11/20/post.html", None, "meituan_tech")
        self._add("https://x/recent", "2026-12-03T00:00:00Z")
        items = self.db.fetch_news_page("domestic", 1, 10)["items"]
        self.assertEqual(items[-1]["url"], "https://tech.meituan.com/2026/11/20/post.html")

    def test_display_prefers_normalized_time(self):
        from app.services.time_display import enrich_news_item

        self.db.upsert_news("t", "https://x/infoq", None, "InfoQ", "Mon, 07 Dec 2026 10:00:00 GMT",
                            region="domestic", source_id="infoq_cn", pubdate_tz="Asia/Shanghai")
        item = enrich_news_item(self.db.fetch_news_page("domestic", 1, 10)["items"][0])
        self.assertEqual(item["published_at_display"], "2026-12-07 10:00")

    def test_future_dates_fall_back_to_first_seen(self):
        self._add("https://x/future", "2099-01-01T00:00:00Z")
        self._add("https://x/now", None)
        with self.db.get_conn() as conn:
            sort_at = conn.execute(
                "SELECT sort_at, first_seen_at FROM news WHERE url = ?", ("https://x/future",)
            ).fetchone()
        self.assertEqual(sort_at["sort_at"], sort_at["first_seen_at"])
        self.assertEqual(self.db.fetch_news_page("domestic", 1, 10)["total"], 2)


if __name__ == "__main__":
    unittest.main()
