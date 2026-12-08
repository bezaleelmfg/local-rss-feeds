# HANDOFF BRIEF - RSS Feeds
Last updated: 2026-12-08
Sources: `E:\Projects\RSS Feeds\HANDOFF.md`, `E:\Projects\RSS Feeds\README.md`, `E:\Projects\RSS Feeds\AGENTS.md`
How to use: Read this first. It is short on purpose (target under 4,000 tokens so any model can load it whole).
If a question needs detail that is not stated here, reply: NOT IN BRIEF - see <doc> section "<name>" (use section 6). Never guess.

## 1. Current state (what is true now)
- Project lives at `E:\Projects\RSS Feeds` and is backed by public GitHub repo `bezaleelmfg/local-rss-feeds` (`main` branch).
- **RSS Feed Studio** Windows desktop app is built (`app/` + `Launch-RSSFeedStudio.vbs`) with Desktop (`E:\Desktop\RSS Feed Studio.lnk`) and Start Menu shortcuts. Runs on Python 3 stdlib + Edge App Mode (no pip dependencies, zero console window).
- App supports auto-discovery & live verification for general websites, TownNews/BLOX local papers (with EU geo-block detection & 1-click GitHub Mirror deploy), YouTube channels, GitHub repos, Google News fallbacks, and full Reddit support (subreddits, individual Reddit post comments via Arctic Shift `comments/search?link_id=...`, users, searches, mobile `/s/` share links), plus Bulk Converter / OPML export and private local History (`%LOCALAPPDATA%\RSSFeedStudio\`).
- GitHub Actions + GitHub Pages (`https://bezaleelmfg.github.io/local-rss-feeds/`) mirrors 32 feeds every 30 minutes (`feeds.json`) with embedded article images (`<enclosure>`, `<media:content>`, and `<img>` in `<description>` + `<content:encoded>`): 9 TownNews local paper feeds, 1 WordPress campus feed (`usustatesman-feed.xml`, 10/10 images via `og:image`), and 22 Reddit subreddit feeds (all of Jeff's Inoreader `Pixel Phone` folder) built from Arctic Shift JSON with all OP images, galleries, and crosspost media.
- `legacy.com/us/obituaries/hjnews/browse` has no native RSS feed and uses a verified Google News RSS URL (titles/links only).
- Reddit shut down native public `.rss` endpoints on 2026-11-13; Arctic Shift RSS (`format=rss` with `after=2026-11-01`) is the primary replacement.

## 2. Open items / next steps
- Jeff: launch **RSS Feed Studio** from the Desktop/Start Menu shortcut to visually inspect the UI and test clicking "Subscribe in Inoreader".
- Jeff: subscribe to the 4 mirrored GitHub Pages `.xml` URLs in Inoreader and confirm article thumbnails render as expected.
- Jeff: approve the updated Active tasks in this brief (`Show-BriefDiff.ps1 -Approve`).

## 3. Hard rules (do not break)
- Never commit secrets, tokens, private notes, or internal IPs/hostnames: `bezaleelmfg/local-rss-feeds` is intentionally PUBLIC so free GitHub Pages serves the XML feeds to Inoreader.
- Always fetch each TownNews feed in its own parallel matrix runner using `curl` (HTTP/2) with retry/backoff, because sequential or `urllib` requests from one Azure runner IP trigger HTTP 429.
- Always keep the `build` and `deploy` GitHub Pages jobs separate (`deploy` needs `build`), because running `upload-pages-artifact` and `deploy-pages` in one job causes missing-artifact failures.
- Always preserve the previously published XML from GitHub Pages as a fallback on upstream fetch failure so Inoreader never receives a 404 or empty feed.
- Always include `after=2026-11-01` (or a recent fixed ISO date) in Arctic Shift Reddit RSS URLs, because unbounded queries return HTTP 422 Timeout.
- Never claim Inoreader rendering is tested unless Jeff confirmed it inside Inoreader; `curl` verification only tests the XML output.

## 4. Key facts
- Local folder: `E:\Projects\RSS Feeds` (Desktop shortcut: `E:\Desktop\RSS Feed Studio.lnk`)
- Desktop app entry: `Launch-RSSFeedStudio.vbs` -> `pythonw.exe app\server.py` (Edge App Mode; private history/profile in `%LOCALAPPDATA%\RSSFeedStudio\`)
- Unit tests: `python -m unittest discover -s tests -v` (7 offline tests in `tests/test_discovery.py`)
- GitHub repo: `https://github.com/bezaleelmfg/local-rss-feeds` (account `bezaleelmfg`, public, branch `main`, GitHub Pages `build_type: workflow`)
- Live Pages base URL: `https://bezaleelmfg.github.io/local-rss-feeds/` (status page at `/`; 32 mirrored feeds defined in `feeds.json`)
- Feed list config: `feeds.json`; fetcher: `scripts/fetch_feeds.py`; workflow: `.github/workflows/update-feeds.yml` (runs every 30 min)

## 5. Recent changes (last ~14 days)
- 2026-11-30: Researched Reddit's 2026-11-13 RSS shutdown; verified Arctic Shift RSS URLs and generated links for 21 Android/Google subreddits.
- 2026-12-01: Verified native BLOX RSS URLs for `hjnews.com` and `cachevalleydaily.com`; identified TownNews EU geo-blocking (`X-IPCountry`) and provided Google News RSS fallbacks.
- 2026-12-08: Built and deployed `bezaleelmfg/local-rss-feeds` GitHub Actions + Pages mirror with embedded article images; moved project to `E:\Projects\RSS Feeds` with Handoff Tools docs; built **RSS Feed Studio** Windows desktop app (`app/`) with Reddit post/subreddit/user/search support, TownNews/general RSS auto-discovery, GitHub Mirror Manager, Bulk/OPML exporter, option tooltips, live deploy watcher, and Desktop/Start Menu shortcuts; upgraded `scripts/fetch_feeds.py` with `og:image` enrichment (`usustatesman-feed.xml`: 10/10 images) and Arctic Shift JSON-to-RSS conversion with OP/gallery/crosspost images; added all 22 subreddits from Jeff's Inoreader `Pixel Phone` folder to `feeds.json`, verified all 22 live on GitHub Pages, and replaced the 23 old Reddit feeds in Inoreader's `Pixel Phone` folder with the 22 new GitHub Pages mirrors (leaving the 2 Google blog feeds untouched).

## 6. Where to look (full docs)
- Mirror architecture, script behavior, and workflow jobs -> `HANDOFF.md` section "1. Architecture (GitHub Actions + GitHub Pages mirror)"
- Mirrored local news URLs and verified item/image counts -> `HANDOFF.md` section "2. Mirrored Local News Feeds (with article images)"
- Google News RSS links for Legacy.com obituaries and local events -> `HANDOFF.md` section "3. Non-Mirrored Feeds (Google News RSS)"
- Arctic Shift Reddit RSS pattern, 21 subreddits, and fallbacks -> `HANDOFF.md` section "4. Reddit RSS Workaround (Arctic Shift)"
- TownNews 429 and GitHub Pages troubleshooting -> `HANDOFF.md` section "5. Troubleshooting Notes"
- Windows desktop app architecture, launchers, and private local state -> `HANDOFF.md` section "6. Windows Desktop App (`RSS Feed Studio`)"
- Commands and agent rules -> `AGENTS.md` sections "Build, test and run" and "Project-specific rules"

## 7. Active tasks
- Find working Reddit RSS replacement for Inoreader and generate 21 subreddit links [DONE]
- Provide working Inoreader RSS feeds for `hjnews.com` (all, news, opinion, local-events), `cachevalleydaily.com`, and `legacy.com` obituaries [DONE]
- Build and deploy GitHub Actions + GitHub Pages mirror with article images for `hjnews.com` and `cachevalleydaily.com` [DONE]
- Move project to `E:\Projects\RSS Feeds` and add standard Handoff Tools docs [DONE]
- Build RSS Feed Studio Windows desktop app with Reddit post/subreddit support, Mirror Manager, and OPML export [DONE]
- Verify mirrored feed thumbnails and RSS Feed Studio UI inside Jeff's Inoreader & desktop session [BLOCKED: waiting on Jeff to launch app and check in Inoreader]
