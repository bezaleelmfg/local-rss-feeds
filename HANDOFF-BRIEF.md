# HANDOFF BRIEF - RSS Feeds
Last updated: 2026-12-08
Sources: `E:\Projects\RSS Feeds\HANDOFF.md`, `E:\Projects\RSS Feeds\README.md`, `E:\Projects\RSS Feeds\AGENTS.md`
How to use: Read this first. It is short on purpose (target under 4,000 tokens so any model can load it whole).
If a question needs detail that is not stated here, reply: NOT IN BRIEF - see <doc> section "<name>" (use section 6). Never guess.

## 1. Current state (what is true now)
- Project lives at `E:\Projects\RSS Feeds` and is backed by public GitHub repo `bezaleelmfg/local-rss-feeds` (`main` branch).
- GitHub Actions + GitHub Pages (`https://bezaleelmfg.github.io/local-rss-feeds/`) mirrors 4 US local news RSS feeds every 30 minutes with embedded article images (`<enclosure>`, `<media:content>`, and `<img>` in `<description>`) for Inoreader:
  - `hjnews-all.xml` (50 items, 47 with images), `hjnews-news.xml` (50 items, 33 with images), `hjnews-opinion.xml` (50 items, 26 with images), `cachevalleydaily.xml` (50 items, 41 with images).
- Both `hjnews.com` and `cachevalleydaily.com` run on TownNews/BLOX CMS with EU geo-blocking (`Vary: X-IPCountry`), which blocks Inoreader's European crawlers directly; mirroring from US GitHub Actions runners solves this and preserves native article images.
- `legacy.com/us/obituaries/hjnews/browse` and `hjnews.com/local-events/` have no native article RSS feeds and currently use verified Google News RSS URLs (titles/links only, no images).
- Reddit shut down native public `.rss` endpoints on 2026-11-13; 21 Android/Google subreddits were converted to verified Arctic Shift RSS URLs (`format=rss` with `after=2026-11-01`).

## 2. Open items / next steps
- Jeff: subscribe to the 4 mirrored GitHub Pages `.xml` URLs in Inoreader and confirm article thumbnails render as expected in Card/Magazine/List views.
- Jeff: review and approve initial Hard rules and Active tasks via `Show-BriefDiff.ps1 -Approve`.
- Optional (if Jeff wants images on obituaries or local events): add a scraper/og:image step in `scripts/fetch_feeds.py` for Legacy.com obituaries and Herald Journal local events.

## 3. Hard rules (do not break)
- Never commit secrets, tokens, private notes, or internal IPs/hostnames: `bezaleelmfg/local-rss-feeds` is intentionally PUBLIC so free GitHub Pages serves the XML feeds to Inoreader.
- Always fetch each TownNews feed in its own parallel matrix runner using `curl` (HTTP/2) with retry/backoff, because sequential or `urllib` requests from one Azure runner IP trigger HTTP 429.
- Always keep the `build` and `deploy` GitHub Pages jobs separate (`deploy` needs `build`), because running `upload-pages-artifact` and `deploy-pages` in one job causes missing-artifact failures.
- Always preserve the previously published XML from GitHub Pages as a fallback on upstream fetch failure so Inoreader never receives a 404 or empty feed.
- Always include `after=2026-11-01` (or a recent fixed ISO date) in Arctic Shift Reddit RSS URLs, because unbounded queries return HTTP 422 Timeout.
- Never claim Inoreader rendering is tested unless Jeff confirmed it inside Inoreader; `curl` verification only tests the XML output.

## 4. Key facts
- Local folder: `E:\Projects\RSS Feeds`
- GitHub repo: `https://github.com/bezaleelmfg/local-rss-feeds` (account `bezaleelmfg`, public, branch `main`, GitHub Pages `build_type: workflow`)
- Live Pages base URL: `https://bezaleelmfg.github.io/local-rss-feeds/` (status page at `/`, feeds at `/hjnews-all.xml`, `/hjnews-news.xml`, `/hjnews-opinion.xml`, `/cachevalleydaily.xml`)
- Feed list config: `feeds.json` (editing and pushing to `main` triggers an immediate rebuild)
- Fetcher script: `scripts/fetch_feeds.py` (Python 3 stdlib + `curl`, no pip dependencies)
- Workflow: `.github/workflows/update-feeds.yml` (runs every 30 minutes via `*/30 * * * *`, manual `workflow_dispatch`, or config/script push)
- GitHub CLI auth: stored in Windows keyring for `bezaleelmfg` (never committed)

## 5. Recent changes (last ~14 days)
- 2026-11-30: Researched Reddit's 2026-11-13 RSS shutdown; verified Arctic Shift RSS URLs and generated links for 21 Android/Google subreddits.
- 2026-12-01: Verified native BLOX RSS URLs for `hjnews.com` and `cachevalleydaily.com`; identified TownNews EU geo-blocking (`X-IPCountry`) blocking Inoreader crawlers and provided Google News RSS fallbacks.
- 2026-12-08: Verified Google News RSS for `legacy.com/us/obituaries/hjnews`, `hjnews.com/opinion`, and `hjnews.com/local-events/`; built and deployed `bezaleelmfg/local-rss-feeds` GitHub Actions + Pages mirror with embedded article images; solved TownNews 429s via parallel matrix runners + `curl` HTTP/2 + exact `c=opinion`; moved project into `E:\Projects\RSS Feeds` with standard Handoff Tools files.

## 6. Where to look (full docs)
- Mirror architecture, script behavior, and workflow jobs -> `HANDOFF.md` section "1. Architecture (GitHub Actions + GitHub Pages mirror)"
- Mirrored local news URLs and verified item/image counts -> `HANDOFF.md` section "2. Mirrored Local News Feeds (with article images)"
- Google News RSS links for Legacy.com obituaries and local events -> `HANDOFF.md` section "3. Non-Mirrored Feeds (Google News RSS)"
- Arctic Shift Reddit RSS pattern, 21 subreddits, and fallbacks -> `HANDOFF.md` section "4. Reddit RSS Workaround (Arctic Shift)"
- TownNews 429 and GitHub Pages troubleshooting -> `HANDOFF.md` section "5. Troubleshooting Notes"
- Commands and agent rules -> `AGENTS.md` sections "Build, test and run" and "Project-specific rules"

## 7. Active tasks
- Find working Reddit RSS replacement for Inoreader and generate 21 subreddit links [DONE]
- Provide working Inoreader RSS feeds for `hjnews.com` (all, news, opinion, local-events), `cachevalleydaily.com`, and `legacy.com` obituaries [DONE]
- Build and deploy GitHub Actions + GitHub Pages mirror with article images for `hjnews.com` and `cachevalleydaily.com` [DONE]
- Move project to `E:\Projects\RSS Feeds` and add standard Handoff Tools docs [DONE]
- Verify mirrored feed thumbnails render inside Jeff's Inoreader account [BLOCKED: waiting on Jeff to subscribe and check in Inoreader]
