# RSS Feed Studio & Local RSS Feeds

Windows desktop app (`RSS Feed Studio`) + GitHub Actions/Pages mirror for automating Inoreader RSS feeds from websites, Reddit (subreddits, individual posts, users, searches), local newspapers, YouTube channels, and GitHub repositories.

## Desktop App (Windows)

Launch via the Desktop/Start Menu shortcut **RSS Feed Studio**, or double-click `Launch-RSSFeedStudio.vbs` (no console window), or run:

```powershell
python app/server.py
```

To recreate the Desktop & Start Menu shortcuts:

```powershell
powershell -File Create-DesktopShortcut.ps1
```

### App Features
- **Discover Feed:** Paste any website URL, subreddit (`r/androidroot`), individual Reddit post URL (tracks new comments + parent subreddit posts), Reddit user/search, YouTube channel, GitHub repo, or TownNews local paper. Live-verifies feeds, shows article thumbnail previews, detects EU geo-blocking (`X-IPCountry`), and offers 1-click Copy, Subscribe in Inoreader, and Add to GitHub Mirror.
- **GitHub Mirror:** Manage `feeds.json`, check live GitHub Pages status, test feeds locally, commit & push updates, and trigger GitHub Actions runs.
- **Bulk & OPML:** Batch-convert lists of subreddits (including Reddit sidebar text) or URLs and export a ready-to-import `.opml` file for Inoreader.
- **History:** Local feed history saved privately under `%LOCALAPPDATA%\RSSFeedStudio\` (never committed to git).

## Mirrored Local News Feeds (GitHub Pages)

Published every 30 minutes at https://bezaleelmfg.github.io/local-rss-feeds/:

- **The Herald Journal — All Articles:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-all.xml
- **The Herald Journal — Local News:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-news.xml
- **The Herald Journal — Opinion:** https://bezaleelmfg.github.io/local-rss-feeds/hjnews-opinion.xml
- **Cache Valley Daily — All Articles:** https://bezaleelmfg.github.io/local-rss-feeds/cachevalleydaily.xml

Each mirrored feed preserves `<enclosure>`, adds `<media:content medium="image">`, and embeds `<img>` in `<description>` so Inoreader shows thumbnails across every layout.

## Tests

```powershell
python -m unittest discover -s tests -v
```
