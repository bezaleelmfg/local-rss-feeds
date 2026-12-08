"""Unit tests for RSS Feed Studio discovery, Reddit parsing, bulk conversion, and OPML export."""

import unittest
import xml.etree.ElementTree as ET

from app.discovery import (
    build_opml,
    bulk_convert,
    discover_feeds,
    normalize_input_url,
    parse_feed_xml,
    slugify_filename,
)


class TestDiscoveryOffline(unittest.TestCase):
    def test_normalize_shorthand(self):
        self.assertEqual(normalize_input_url("r/androidroot"), "https://www.reddit.com/r/androidroot/")
        self.assertEqual(normalize_input_url("u/spez"), "https://www.reddit.com/user/spez/")
        self.assertEqual(normalize_input_url("://www.hjnews.com/news/"), "https://www.hjnews.com/news/")
        self.assertEqual(normalize_input_url("hjnews.com/news/"), "https://hjnews.com/news/")

    def test_reddit_subreddit_candidates(self):
        res = discover_feeds("https://www.reddit.com/r/GooglePixel/", {"verify": False})
        self.assertTrue(res["ok"])
        self.assertEqual(res["meta"]["reddit_type"], "subreddit")
        urls = [c["url"] for c in res["candidates"]]
        self.assertTrue(any("arctic-shift.photon-reddit.com/api/posts/search?subreddit=GooglePixel" in u for u in urls))
        self.assertTrue(any("format=rss" in u and "after=" in u for u in urls))
        self.assertTrue(all(c["suggested_mirror_file"].endswith(".xml") for c in res["candidates"]))
        self.assertTrue(any("news.google.com/rss/search" in u for u in urls))

    def test_reddit_post_candidates(self):
        post_url = "https://www.reddit.com/r/androidroot/comments/1y9fyl7/gsi_custom_rom_for_samsung_galaxy_a41_sma415f/"
        res = discover_feeds(post_url, {"verify": False})
        self.assertTrue(res["ok"])
        self.assertEqual(res["meta"]["reddit_type"], "post")
        self.assertEqual(res["meta"]["post_id"], "1y9fyl7")
        cands = res["candidates"]
        self.assertEqual(cands[0]["kind"], "reddit-comments")
        self.assertIn("api/comments/search?link_id=1y9fyl7", cands[0]["url"])
        self.assertIn("format=rss", cands[0]["url"])
        self.assertTrue(any(c["kind"] == "reddit-posts" for c in cands))

    def test_reddit_user_and_search(self):
        res_user = discover_feeds("https://www.reddit.com/user/testuser", {"verify": False})
        self.assertEqual(res_user["meta"]["reddit_type"], "user")
        self.assertTrue(any("author=testuser" in c["url"] for c in res_user["candidates"]))

        res_search = discover_feeds("https://www.reddit.com/r/androidroot/search/?q=magisk", {"verify": False})
        self.assertEqual(res_search["meta"]["reddit_type"], "search")
        self.assertTrue(any("query=magisk" in c["url"] for c in res_search["candidates"]))

    def test_bulk_convert_markdown_and_posts(self):
        sample = """
        [r/Android](https://www.reddit.com/r/Android) 3,207,346 members
        [r/GooglePixel](https://www.reddit.com/r/GooglePixel) 1,257,991 members
        https://www.reddit.com/r/androidroot/comments/1y9fyl7/test/
        https://www.legacy.com/us/obituaries/hjnews/browse
        """
        items = bulk_convert(sample)
        self.assertEqual(len(items), 4)
        self.assertIn("subreddit=Android", items[0]["feed_url"])
        self.assertIn("subreddit=GooglePixel", items[1]["feed_url"])
        self.assertIn("link_id=1y9fyl7", items[2]["feed_url"])
        self.assertIn("site%3Alegacy.com%2Fus%2Fobituaries%2Fhjnews", items[3]["feed_url"])

        opml = build_opml(items, folder_name="My Feeds")
        root = ET.fromstring(opml)
        outlines = root.findall(".//outline[@type='rss']")
        self.assertEqual(len(outlines), 4)

    def test_parse_rss_with_enclosure(self):
        xml = b"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel><title>Sample</title>
        <item>
          <title>Story 1</title>
          <link>https://example.com/1</link>
          <description>Hello &amp; world</description>
          <enclosure url="https://example.com/img.jpg" type="image/jpeg" />
        </item></channel></rss>"""
        ok, fmt, title, count, imgs, previews = parse_feed_xml(xml)
        self.assertTrue(ok)
        self.assertEqual(fmt, "RSS 2.0")
        self.assertEqual(title, "Sample")
        self.assertEqual(count, 1)
        self.assertEqual(imgs, 1)
        self.assertEqual(previews[0].image, "https://example.com/img.jpg")

    def test_slugify_filename(self):
        self.assertEqual(slugify_filename("HJNews Opinion!"), "hjnews-opinion.xml")


if __name__ == "__main__":
    unittest.main()
