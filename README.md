# Local RSS Feeds

GitHub Actions + GitHub Pages mirror for US local news RSS feeds (`hjnews.com` and `cachevalleydaily.com`) that geo-block European RSS crawlers like Inoreader.

## Feeds

Published every 30 minutes at `https://bezaleelmfg.github.io/local-rss-feeds/`:

- **The Herald Journal — All Articles:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-all.xml
- **The Herald Journal — Local News:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-news.xml
- **The Herald Journal — Opinion:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-opinion.xml
- **Cache Valley Daily — All Articles:** https://bezaleelmfg.github.io/local-rss-feeds/cachevalleydaily.xml

Each feed preserves the native `<enclosure>` image, adds `<media:content medium="image">`, and embeds an `<img>` tag at the top of `<description>` so Inoreader displays thumbnails in every view.

## Adding or editing feeds

Edit `feeds.json` and push to `main` (or edit directly in the GitHub web UI). The workflow runs automatically on every change and every 30 minutes.
