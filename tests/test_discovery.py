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

    def test_telegram_discovery_and_parser(self):
        from scripts.fetch_feeds import build_rss_from_telegram_html

        self.assertEqual(normalize_input_url("@ksunext"), "https://t.me/s/ksunext")
        res = discover_feeds("https://t.me/ksunext", {"verify": False})
        self.assertTrue(res["ok"])
        self.assertEqual(res["meta"]["detected_platform"], "Telegram Channel")
        self.assertEqual(res["candidates"][0]["kind"], "telegram")
        self.assertEqual(res["candidates"][0]["url"], "https://t.me/s/ksunext")
        self.assertEqual(res["candidates"][0]["suggested_mirror_file"], "tg-ksunext.xml")

        sample_html = b"""
        <div class="tgme_channel_info_header_title"><span dir="auto">Sample Channel</span></div>
        <div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="sample/1">
          <div class="tgme_widget_message_text js-message_reply_text">Old quoted reply</div>
          <div class="tgme_widget_message_text js-message_text"><b>v2.0 beta</b> released <i class="emoji" style="background-image:url('//t.me/e.png')"><b>\xf0\x9f\x9a\x80</b></i></div>
          <div class="tgme_widget_message_document_title">app-v2.0.apk</div>
          <div class="tgme_widget_message_document_extra">12.4 MB</div>
          <a class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn.example/pic.jpg')"></a>
          <time datetime="2026-12-10T12:00:00+00:00">12:00</time>
        </div></div>
        """
        xml_bytes, items, imgs = build_rss_from_telegram_html(
            sample_html,
            "https://bezaleelmfg.github.io/local-rss-feeds/tg-sample.xml",
            "Sample Channel (Telegram)",
            "https://t.me/s/sample",
        )
        self.assertEqual(items, 1)
        self.assertEqual(imgs, 1)
        ok, fmt, title, count, img_count, previews = parse_feed_xml(xml_bytes)
        self.assertTrue(ok)
        self.assertEqual(fmt, "RSS 2.0")
        self.assertEqual(title, "Sample Channel (Telegram)")
        self.assertEqual(count, 1)
        self.assertEqual(img_count, 1)
        self.assertIn("v2.0 beta", previews[0].title)
        self.assertNotIn("Old quoted reply", previews[0].title)
        self.assertEqual(previews[0].image, "https://cdn.example/pic.jpg")

    def test_google_news_reddit_fallback_sorts_newest_first(self):
        from scripts.fetch_feeds import build_rss_from_google_news_reddit

        gnews_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>site:reddit.com/r/GooglePixel</title>
        <item>
          <title>Older relevant post - Reddit</title>
          <link>https://news.google.com/rss/articles/old</link>
          <guid isPermaLink="false">old-1</guid>
          <pubDate>Tue, 15 Dec 2026 08:00:00 GMT</pubDate>
          <description>Old item</description>
        </item>
        <item>
          <title>Brand new Pixel update - Reddit</title>
          <link>https://news.google.com/rss/articles/new</link>
          <guid isPermaLink="false">new-2</guid>
          <pubDate>Mon, 21 Dec 2026 22:10:00 GMT</pubDate>
          <description>New item</description>
        </item>
        </channel></rss>"""

        xml_bytes, count, imgs = build_rss_from_google_news_reddit(
            gnews_xml,
            "https://bezaleelmfg.github.io/local-rss-feeds/reddit-googlepixel.xml",
            "r/GooglePixel",
            "GooglePixel",
        )
        self.assertEqual(count, 2)
        self.assertEqual(imgs, 0)
        ok, fmt, title, parsed_count, _, previews = parse_feed_xml(xml_bytes)
        self.assertTrue(ok)
        self.assertEqual(fmt, "RSS 2.0")
        self.assertEqual(title, "r/GooglePixel")
        self.assertEqual(parsed_count, 2)
        self.assertEqual(previews[0].title, "Brand new Pixel update")
        self.assertEqual(previews[1].title, "Older relevant post")

    def test_parse_reddit_embed_html_extracts_op_images_and_body(self):
        from scripts.fetch_feeds import _parse_reddit_embed_html

        embed_html = """
        <img class="rounded-full" alt="subreddit icon" src="https://styles.redditmedia.com/icon.png">
        <img class="h-full w-full" alt="r/androidthemes - [Theme] Cyan" src="https://preview.redd.it/theme-cyan-1.png?width=640&amp;s=abc">
        <img class="h-full w-full" alt="r/androidthemes - [Theme] Cyan" src="https://preview.redd.it/theme-cyan-2.png?width=640&amp;s=def">
        <img alt="Media error" src="https://preview.redd.it/theme-cyan-1.png?width=640&amp;s=abc">
        <a href="https://www.reddit.com/user/test_author/">u/test_author</a>
        <div id="t3_abc123-post-rtjson-content" class="md"><p>My custom setup details.</p></div>
        """
        res = _parse_reddit_embed_html(embed_html)
        self.assertEqual(res["author"], "test_author")
        self.assertEqual(
            res["images"],
            [
                "https://preview.redd.it/theme-cyan-1.png?width=640&s=abc",
                "https://preview.redd.it/theme-cyan-2.png?width=640&s=def",
            ],
        )
        self.assertIn("My custom setup details.", res["body_html"])

    def test_extract_feed_from_cache_tarball_fresh_and_stale(self):
        import datetime as dt
        import io
        import json
        import tarfile
        from scripts.fetch_feeds import extract_feed_from_cache_tarball

        sample_xml = b"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel><title>r/androidthemes</title>
        <item><title>Cyan</title><link>https://www.reddit.com/r/androidthemes/comments/1/</link>
        <enclosure url="https://preview.redd.it/a.png" type="image/png" length="0" /></item>
        </channel></rss>"""

        def make_tar(ts_iso: str) -> bytes:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                mb = json.dumps({"generated_at_utc": ts_iso}).encode("utf-8")
                ti = tarfile.TarInfo("meta.json")
                ti.size = len(mb)
                tf.addfile(ti, io.BytesIO(mb))
                fi = tarfile.TarInfo("reddit-androidthemes.xml")
                fi.size = len(sample_xml)
                tf.addfile(fi, io.BytesIO(sample_xml))
            return buf.getvalue()

        fresh_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        hit = extract_feed_from_cache_tarball(make_tar(fresh_iso), "reddit-androidthemes.xml")
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1], 1)
        self.assertEqual(hit[2], 1)

        stale_iso = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIsNone(extract_feed_from_cache_tarball(make_tar(stale_iso), "reddit-androidthemes.xml"))


if __name__ == "__main__":
    unittest.main()
