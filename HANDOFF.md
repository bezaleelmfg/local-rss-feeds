# HANDOFF - RSS Feeds

Full reference for Inoreader RSS feed workarounds, mirrored local news feeds, and Reddit replacements.

## 1. Architecture (GitHub Actions + GitHub Pages mirror)

- **Local folder:** `E:\Projects\RSS Feeds`
- **GitHub repository:** https://github.com/bezaleelmfg/local-rss-feeds (intentionally **public** for free GitHub Pages + unlimited Actions minutes)
- **Live Pages site:** https://bezaleelmfg.github.io/local-rss-feeds/
- **Config:** `feeds.json` lists every mirrored feed (`file`, `title`, `url`).
- **Script:** `scripts/fetch_feeds.py` (Python 3 stdlib only, calls `curl` for HTTP/2 with `urllib` fallback).
  - Enhances each `<item>` that has an image `<enclosure>` (or `media:content` / `media:thumbnail`) by ensuring `<media:content medium="image">` exists and prepending `<p><img src="..." alt="" /></p>` to `<description>` so Inoreader displays article thumbnails in all views.
  - Rewrites `<atom:link rel="self">` to the GitHub Pages URL.
  - On upstream fetch error, downloads the previously published XML from GitHub Pages so transient 429/5xx errors never erase a feed.
- **Workflow:** `.github/workflows/update-feeds.yml`
  - Schedule: every 30 minutes (`cron: "*/30 * * * *"`), plus `workflow_dispatch` and `push` to `main` when `feeds.json`, `scripts/fetch_feeds.py`, or the workflow file changes.
  - Jobs: `plan` (reads `feeds.json` into matrix) -> `fetch` (one `ubuntu-latest` runner per feed in parallel) -> `build` (merges artifacts, generates `index.html`, uploads Pages artifact) -> `deploy` (`actions/deploy-pages@v4`).
  - Note: `build` and `deploy` must remain separate jobs (`deploy` `needs: build`) so `deploy-pages` reliably sees the uploaded `github-pages` artifact.

## 2. Mirrored Local News Feeds (with article images)

Why mirrored: `hjnews.com` (The Herald Journal) and `cachevalleydaily.com` (Cache Valley Daily) both run on TownNews/BLOX CMS with `Vary: X-IPCountry` (geo-blocking EU IPs for GDPR; `hjnews.com` also sits behind Cloudflare). Inoreader's crawlers run from Europe and get blocked when polling the native TownNews RSS URLs directly.

Mirrored Inoreader URLs (all 4 verified live on 2026-12-08):

| Feed | Mirrored Inoreader URL | Native Source | Verified Counts (2026-12-08) |
| --- | --- | --- | --- |
| The Herald Journal — All Articles | https://bezaleelmfg.github.io/local-rss-feeds/hjnews-all.xml | `https://www.hjnews.com/search/?f=rss&t=article&l=50&s=start_time&sd=desc` | 50 items, 47 with images |
| The Herald Journal — Local News | https://bezaleelmfg.github.io/local-rss-feeds/hjnews-news.xml | `https://www.hjnews.com/search/?f=rss&t=article&c=news&l=50&s=start_time&sd=desc` | 50 items, 33 with images |
| The Herald Journal — Opinion | https://bezaleelmfg.github.io/local-rss-feeds/hjnews-opinion.xml | `https://www.hjnews.com/search/?f=rss&t=article&c=opinion&l=50&s=start_time&sd=desc` | 50 items, 26 with images |
| The Herald Journal — Local Events | https://bezaleelmfg.github.io/local-rss-feeds/hjnews-local-events.xml | `https://www.hjnews.com/search/?f=rss&t=article&c=local-events&l=50&s=start_time&sd=desc` | 50 items, 27 with images |
| Cache Valley Daily — All Articles | https://bezaleelmfg.github.io/local-rss-feeds/cachevalleydaily.xml | `https://www.cachevalleydaily.com/search/?f=rss&t=article&l=50&s=start_time&sd=desc` | 50 items, 41 with images |

## 3. Non-Mirrored Feeds (Google News RSS)

These pages have no native TownNews article RSS feed (Legacy.com has no native RSS; `hjnews.com/local-events/` embeds an Evvnt calendar widget). Verified live via Google News RSS (titles & links only, no embedded images):

- **Herald Journal Obituaries (Legacy.com):**
  https://news.google.com/rss/search?q=site:legacy.com/us/obituaries/hjnews+when:7d&hl=en-US&gl=US&ceid=US:en
- **Herald Journal Local Events:**
  https://news.google.com/rss/search?q=site:hjnews.com/local-events+when:14d&hl=en-US&gl=US&ceid=US:en

*(Google News fallbacks for the mirrored sites, if ever needed: `site:hjnews.com+when:7d`, `site:hjnews.com/news+when:7d`, `site:hjnews.com/opinion+when:14d`, `site:cachevalleydaily.com+when:7d`.)*

## 4. Reddit RSS Workaround (Arctic Shift)

Reddit permanently shut down native public `.rss` endpoints on **2026-11-13** (and unauthenticated `.json` returns `403 Blocked`).

Working drop-in replacement using Arctic Shift (verified live on 2026-11-30; returns valid RSS 2.0 XML with full post HTML, direct Reddit links, and ~2–3 min lag):
- Pattern: `https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=<NAME>&sort=desc&after=2026-11-01&limit=25&format=rss`
- Keep `after=2026-11-01` (any fixed recent ISO date): omitting `after=` caused `422 Timeout` or ~17s responses; bounding it makes queries fast while `sort=desc` continues returning newest posts.
- Subreddit casing is preserved in `<title>` (verified with `GooglePixel`).

Configured subreddits (21):
- `Android`, `AndroidHelp`, `AndroidPC`, `AndroidPreviews`, `AndroidQuestions`, `Androidheadunits`, `GooglePixel`, `RootAndroid`, `ShizukuforAndroid`, `android_beta`, `android_devs`, `androidapps`, `androiddev`, `androidroot`, `beta`, `droidappshowcase`, `fossdroid`, `google`, `livewallpapers`, `pixel_phones`, `smartlauncher`

Fallback for Reddit if Arctic Shift is down or rate-limits:
- **Built-in automatic failover in `scripts/fetch_feeds.py` (added 2026-12-21, upgraded 2026-12-26):** During Arctic Shift's Dec 17–26, 2026 outage (`ArthurHeitmann/arctic_shift#99`, HTTP 500 `Technical difficulties`), `fetch_one` automatically fails fast on Arctic Shift 5xx errors and falls back to **Google News RSS** (`site:reddit.com/r/<NAME> when:7d` -> `30d` -> `any`), sorts items strictly newest-first (up to 35 items), strips `" - Reddit"`, decodes `news.google.com/rss/articles/...` links to direct `https://www.reddit.com/r/...` URLs via `batchexecute`, and attempts to enrich OP/gallery images + author + post body via `https://embed.reddit.com/...`.
  - **Work homelab 30-minute enricher (added 2026-12-26):** Because Reddit blocks `embed.reddit.com` from GitHub Actions' Azure datacenter IPs while non-datacenter ISP IPs receive `HTTP 200` with full OP/gallery images and post bodies, a 30-minute `systemd` timer (`rss-feeds.timer`, `*:10,40:00`) on Jeff's Work homelab runs `fetch_feeds.py --reddit-only --no-homelab-cache --upload-release bezaleelmfg/local-rss-feeds` (outbound HTTPS only, no Caddy/DNS exposure, no git history bloat). It uploads `reddit-feeds-latest.tar.gz` to the `homelab-cache` prerelease on GitHub Releases using a single-repo fine-grained PAT in `/home/bezaleel/rss-feeds/.env` (`chmod 600`, `GITHUB_TOKEN`, never committed). GitHub Actions consumes `homelab-cache` as **Tier 2** (if `< 4 hours` old) whenever Arctic Shift (Tier 1) is offline, falling back to **Tier 3** (direct Google News RSS) if the cache is stale. Verified live 2026-12-26 on GitHub Pages: 31/34 Reddit feeds served via `homelab-cache` with 161+ OP images.
- Direct Google News RSS: `https://news.google.com/rss/search?q=site:reddit.com/r/<NAME>+when:7d&hl=en-US&gl=US&ceid=US:en`
- Personal Cloudflare Worker: `iamfromreallife/cloudfaredredditfeeds` on GitHub.

## 5. Troubleshooting Notes

- **TownNews HTTP 429 on GitHub Actions:** Fetching multiple `hjnews.com` feeds sequentially from one runner IP (or using Python `urllib` + wildcard `c=opinion*`) triggered HTTP 429. Splitting into one matrix job per feed + using `curl` (HTTP/2) + exact `c=opinion` resolved it cleanly (all 4 feeds succeeded on run `48146533342`).
- **GitHub Pages `No artifacts named "github-pages"`:** Occurred when `upload-pages-artifact@v3` and `deploy-pages@v4` ran in the same job. Splitting `build` and `deploy` (`needs: build`) fixed it.
- **Cache Valley Daily old `/feed/` URL:** Returns HTTP 404 because they migrated from WordPress to TownNews/BLOX CMS.

## 6. Windows Desktop App (`RSS Feed Studio`)

- **Files:** `app/server.py`, `app/discovery.py`, `app/mirror.py`, `app/build_icon.py`, `app/static/` (`index.html`, `styles.css`, `app.js`), `app/assets/` (`icon.svg`, `icon.ico`), `Launch-RSSFeedStudio.vbs`, `Launch-RSSFeedStudio.ps1`, `Create-DesktopShortcut.ps1`, `tests/test_discovery.py`.
- **Runtime:** Python 3 stdlib `ThreadingHTTPServer` bound to `127.0.0.1:<random-port>` + Edge App Mode (`msedge.exe --app=...` using dedicated profile in `%LOCALAPPDATA%\RSSFeedStudio\edge-profile`). Shuts down automatically when the window closes via heartbeat/beacon.
- **Inoreader deep-links:** Clicking "Subscribe in Inoreader" calls `/api/open-url` (`webbrowser.open`) so `https://www.inoreader.com/?add_feed=<encoded>` opens in Jeff's normal logged-in default browser rather than the isolated Edge App Mode profile.
- **Reddit support:** Handles subreddits (`r/...`), individual Reddit posts (`/r/.../comments/<id>/...` via Arctic Shift `/api/comments/search?link_id=<id>&format=rss`, plus parent subreddit posts), mobile share links (`/s/...` and `redd.it`), user profiles (`u/...`), and subreddit searches, with Google News RSS fallbacks.
- **Private local state:** History (`history.json`) and Edge app profile live strictly in `%LOCALAPPDATA%\RSSFeedStudio\` so nothing personal is ever committed to the public GitHub repo.
- **Shortcuts:** Created on Desktop (`E:\Desktop\RSS Feed Studio.lnk`) and Start Menu Programs (`...\Start Menu\Programs\RSS Feed Studio.lnk`).

## 7. Public Telegram Channel Mirroring

- **How it works:** Public Telegram broadcast channels expose a static web preview at `https://t.me/s/<handle>`. `scripts/fetch_feeds.py` detects any `t.me/<handle>` or `t.me/s/<handle>` entry in `feeds.json`, fetches the web preview HTML, and parses each `tgme_widget_message_wrap` into an RSS 2.0 `<item>` (newest first):
  - Extracts main post text (`tgme_widget_message_text js-message_text`, skipping reply quotes), unwraps Telegram emoji `<i>` tags, strips inline `onclick` confirmations.
  - Embeds photos (`tgme_widget_message_photo_wrap`), video thumbnails (`tgme_widget_message_video_thumb`), and link preview images (`link_preview_image`) as `<img src="...">`, `<enclosure>`, and `<media:content>`.
  - Lists attached files (`tgme_widget_message_document_title` + size) for beta/CI APK channels.
- **Limitations:** Works only for **public broadcast channels** with `t.me/s/` previews. Telegram group chats and private channels do not expose `t.me/s/` previews and cannot be mirrored.
- **RSS Feed Studio support:** Pasting `@handle` or `https://t.me/<handle>` in Discover live-verifies whether the channel has a public preview, shows recent posts/thumbnails, and offers 1-click **Add to GitHub Mirror** (`tg-<handle>.xml`).
- **Currently mirrored channels (13):** `tg-ksunext.xml`, `tg-mmrlapp.xml`, `tg-mmrlci.xml`, `tg-shizukuapp.xml`, `tg-appmanagerchannel.xml`, `tg-inure-app-manager.xml`, `tg-swiftbackupupdates.xml`, `tg-drdsprojects.xml`, `tg-lsposed.xml`, `tg-lsposedarchives.xml`, `tg-droidify.xml`, `tg-smartlauncher.xml`, `tg-osmand-news.xml`.


