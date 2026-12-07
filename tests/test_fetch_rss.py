import unittest
from unittest.mock import patch

from app.services.fetch_rss import fetch_feed


RSS = b'<rss version="2.0"><channel><title>News</title><item><title>Example</title><link>https://example.org/story</link></item></channel></rss>'


class FeedFallbackTests(unittest.TestCase):
    @patch("app.services.fetch_rss._fetch_feed_bytes")
    def test_html_response_tries_alternate(self, fetch):
        fetch.side_effect = [b"<html><body>Access denied</body></html>", RSS]
        rows = fetch_feed("https://example.org/feed", alt_urls=["https://example.org/rss"])
        self.assertEqual(rows[0][:2], ("Example", "https://example.org/story"))
        self.assertEqual(fetch.call_count, 2)

    @patch("app.services.fetch_rss._fetch_feed_bytes", return_value=RSS)
    def test_valid_primary_does_not_request_alternate(self, fetch):
        self.assertEqual(len(fetch_feed("https://example.org/feed", alt_urls=["https://example.org/rss"])), 1)
        self.assertEqual(fetch.call_count, 1)

    @patch("app.services.fetch_rss._fetch_feed_bytes")
    def test_entries_without_links_try_alternate(self, fetch):
        fetch.side_effect = [b'<rss><channel><item><title>No link</title></item></channel></rss>', RSS]
        self.assertEqual(len(fetch_feed("https://example.org/feed", alt_urls=["https://example.org/rss"])), 1)
        self.assertEqual(fetch.call_count, 2)

    @patch("app.services.fetch_rss._fetch_feed_bytes", return_value=None)
    def test_all_failed_endpoints_return_empty(self, fetch):
        self.assertEqual(fetch_feed("https://example.org/feed", alt_urls=["https://example.org/rss"]), [])
        self.assertEqual(fetch.call_count, 2)
