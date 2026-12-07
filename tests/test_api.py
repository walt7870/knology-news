import os
import tempfile
import unittest
from importlib import reload
from unittest.mock import patch

from fastapi.testclient import TestClient


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.update(DATA_DIR=self.tmp.name, UPDATE_TOKEN="", LOGIN_PASSWORD="", UPDATE_MIN_INTERVAL="900")
        import app.config
        import app.repositories.db
        import app.main

        reload(app.config)
        reload(app.repositories.db)
        self.main = reload(app.main)
        self.client = TestClient(self.main.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for k in ("DATA_DIR", "UPDATE_TOKEN", "LOGIN_PASSWORD", "UPDATE_MIN_INTERVAL"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def _wait_idle(self):
        self.assertTrue(self.main._update_lock.acquire(timeout=5))
        self.main._update_lock.release()

    def test_forged_legacy_cookie_is_rejected(self):
        self.client.cookies.set("knology_session", "legacy", path="/knology-news")
        r = self.client.get("/knology-news/api/auth/me")
        self.assertFalse(r.json()["authenticated"])

    def test_manual_update_is_rate_limited(self):
        with patch.object(self.main, "run_all", return_value={}) as run:
            self.assertEqual(self.client.post("/knology-news/api/update").status_code, 202)
            self._wait_idle()
            r = self.client.post("/knology-news/api/update")
        self.assertEqual(r.status_code, 429)
        self.assertIn("retry-after", r.headers)
        self.assertEqual(run.call_count, 1)

    def test_update_token_checked_without_500(self):
        with patch.object(self.main, "UPDATE_TOKEN", "s3cret"), patch.object(self.main, "run_all", return_value={}):
            self.assertEqual(self.client.post("/knology-news/api/update", headers={"X-Update-Token": "wrong"}).status_code, 401)
            self.assertEqual(self.client.post("/knology-news/api/update", headers={"X-Update-Token": "s3cret"}).status_code, 202)
            self._wait_idle()

    def test_news_endpoint(self):
        r = self.client.get("/knology-news/api/news?region=domestic")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 0)


if __name__ == "__main__":
    unittest.main()
