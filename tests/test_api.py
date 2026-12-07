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

    def test_login_is_rate_limited_per_client(self):
        body = {"username": "nobody", "password": "wrong-password"}
        codes = [self.client.post("/knology-news/api/auth/login", json=body).status_code for _ in range(11)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_real_ip_header_only_trusted_from_local_proxy(self):
        from starlette.requests import Request

        def req(peer, real):
            return Request({"type": "http", "client": (peer, 1), "headers": [(b"x-real-ip", real.encode())]})

        self.assertEqual(self.main._client_ip(req("127.0.0.1", "203.0.113.9")), "203.0.113.9")
        self.assertEqual(self.main._client_ip(req("198.51.100.7", "203.0.113.9")), "198.51.100.7")

    def test_session_cookie_secure_behind_https_proxy(self):
        body = {"username": "alice_01", "password": "correct-horse"}
        r = self.client.post("/knology-news/api/auth/register", json=body)
        self.assertNotIn("secure", r.headers["set-cookie"].lower())
        self.main._register_limiter._hits.clear()
        with patch.object(self.main, "_TRUSTED_PROXIES", {"testclient"}):
            r = self.client.post("/knology-news/api/auth/login", json=body, headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("secure", r.headers["set-cookie"].lower())

    def test_news_endpoint(self):
        r = self.client.get("/knology-news/api/news?region=domestic")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 0)


if __name__ == "__main__":
    unittest.main()
