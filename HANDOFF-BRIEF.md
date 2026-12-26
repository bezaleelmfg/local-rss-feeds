# HANDOFF BRIEF - RSS Feeds
Last updated: 2026-12-26
Sources: `E:\Projects\RSS Feeds\HANDOFF.md`, `E:\Projects\RSS Feeds\README.md`, `E:\Projects\RSS Feeds\AGENTS.md`
How to use: Read this first. It is short on purpose (target under 4,000 tokens so any model can load it whole).
If a question needs detail that is not stated here, reply: NOT IN BRIEF - see <doc> section "<name>" (use section 6). Never guess.

## 1. Current state (what is true now)
- Project lives at `E:\Projects\RSS Feeds` and is backed by public GitHub repo `bezaleelmfg/local-rss-feeds` (`main` branch).
- **RSS Feed Studio** Windows desktop app is built (`app/` + `Launch-RSSFeedStudio.vbs`) with Desktop (`E:\Desktop\RSS Feed Studio.lnk`) and Start Menu shortcuts. Runs on Python 3 stdlib + Edge App Mode (no pip dependencies, zero console window).
- App supports auto-discovery & live verification for general websites, TownNews/BLOX local papers (with EU geo-block detection & 1-click GitHub Mirror deploy), YouTube channels, GitHub repos, public Telegram broadcast channels (`t.me/<handle>` / `@handle`), Google News fallbacks, and full Reddit support (subreddits, individual Reddit post comments via Arctic Shift `comments/search?link_id=...`, users, searches, mobile `/s/` share links), plus Bulk Converter / OPML export and private local History (`%LOCALAPPDATA%\RSSFeedStudio\`).
- GitHub Actions + GitHub Pages (`https://bezaleelmfg.github.io/local-rss-feeds/`) mirrors 57 feeds every 30 minutes (`feeds.json`) with embedded images (`<enclosure>`, `<media:content>`, and `<img>` in `<description>` + `<content:encoded>`): 9 TownNews local paper feeds, 1 WordPress campus feed (`usustatesman-feed.xml`, 10/10 images via `og:image`), 34 Reddit subreddit feeds (Inoreader `Pixel Phone` and `Pixel Watch` folders) built from Arctic Shift JSON with all OP/gallery/crosspost media, and 13 public Telegram broadcast channels (`tg-*.xml`, parsed from `t.me/s/<handle>` with images and APK/file attachments).
- `legacy.com/us/obituaries/hjnews/browse` has no native RSS feed and uses a verified Google News RSS URL (titles/links only).
- Reddit shut down native public `.rss` endpoints on 2026-11-13; `scripts/fetch_feeds.py` uses a 3-tier pipeline for Reddit feeds: **Tier 1** Arctic Shift JSON (auto-recovers when online), **Tier 2** `homelab-cache` GitHub Release tarball (updated every 30 min by `rss-feeds.timer` on Jeff's Work homelab with full `embed.reddit.com` OP/gallery images, authors, post bodies, and direct `reddit.com` links — 100% outbound HTTPS, zero Caddy exposure), and **Tier 3** direct Google News RSS fallback. As of 2026-12-26 Arctic Shift is still offline (`HTTP 500`, `ArthurHeitmann/arctic_shift#99`), and GitHub Pages is serving 31/34 Reddit feeds via `homelab-cache` (161+ OP images live).

## 2. Open items / next steps
- Jeff: paste a fine-grained GitHub PAT scoped ONLY to `bezaleelmfg/local-rss-feeds` (`Contents: Read and write`) into `/home/bezaleel/rss-feeds/.env` (`GITHUB_TOKEN=github_pat_...`, `chmod 600`) on the Work homelab so the 30-minute `rss-feeds.timer` auto-uploads `reddit-feeds-latest.tar.gz` to the `homelab-cache` release.
- Optional: remove the unfoldered top-level `Reddit — r/pixel_phones` duplicate in Inoreader if no longer needed, or convert any other Inoreader folders with Reddit feeds.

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
- Unit tests: `python -m unittest discover -s tests -v` (11 offline tests in `tests/test_discovery.py`)
- GitHub repo: `https://github.com/bezaleelmfg/local-rss-feeds` (account `bezaleelmfg`, public, branch `main`, GitHub Pages `build_type: workflow`)
- Live Pages base URL: `https://bezaleelmfg.github.io/local-rss-feeds/` (status page at `/`; 57 mirrored feeds defined in `feeds.json`)
- Feed list config: `feeds.json`; fetcher: `scripts/fetch_feeds.py`; workflow: `.github/workflows/update-feeds.yml` (runs every 30 min)

## 5. Recent changes (last ~14 days)
- 2026-11-30: Researched Reddit's 2026-11-13 RSS shutdown; verified Arctic Shift RSS URLs and generated links for 21 Android/Google subreddits.
- 2026-12-01: Verified native BLOX RSS URLs for `hjnews.com` and `cachevalleydaily.com`; identified TownNews EU geo-blocking (`X-IPCountry`) and provided Google News RSS fallbacks.
- 2026-12-08: Built and deployed `bezaleelmfg/local-rss-feeds` GitHub Actions + Pages mirror with embedded article images; moved project to `E:\Projects\RSS Feeds` with Handoff Tools docs; built **RSS Feed Studio** Windows desktop app (`app/`) with Reddit post/subreddit/user/search support, TownNews/general RSS auto-discovery, GitHub Mirror Manager, Bulk/OPML exporter, option tooltips, live deploy watcher, and Desktop/Start Menu shortcuts; upgraded `scripts/fetch_feeds.py` with `og:image` enrichment (`usustatesman-feed.xml`: 10/10 images) and Arctic Shift JSON-to-RSS conversion with OP/gallery/crosspost images; mirrored and replaced all Reddit feeds in Inoreader's `Pixel Phone` (23 old → 22 mirrored) and `Pixel Watch` (12 old → 12 mirrored) folders via OPML import (44 mirrored feeds total on GitHub Pages).
- 2026-12-10: Added public Telegram broadcast channel (`t.me/s/<handle>`) HTML-to-RSS support (with images, video thumbs, emoji unwrapping, and APK/file attachments) to `scripts/fetch_feeds.py` and **RSS Feed Studio** (`app/discovery.py`, UI, and unit test); added 13 Android app Telegram channels to `feeds.json` (57 mirrored feeds live on GitHub Pages); imported all 71 app update feeds (13 mirrored Telegram channels + 58 direct GitHub/GitLab Releases Atom feeds) into Inoreader's `Apps` folder via OPML (71/71 succeeded, 0 errors).
- 2026-12-26: Verified Arctic Shift still offline (`HTTP 500`); added Google News URL decoding + `embed.reddit.com` OP/gallery image & post body extraction + `homelab-cache` GitHub Release producer/consumer (`scripts/fetch_feeds.py`, 11/11 unit tests); deployed 30-minute `rss-feeds.timer` (`*:10,40`) on Jeff's Work homelab (`/home/bezaleel/rss-feeds/`, outbound HTTPS only); uploaded initial tarball and verified live on GitHub Pages (31/34 Reddit feeds via `homelab-cache`, 161+ OP images live).
- 2026-12-21: Diagnosed Pixel Phone / Pixel Watch Reddit feeds stalling after Dec 17 due to Arctic Shift outage (`HTTP 500`, `ArthurHeitmann/arctic_shift#99`); added automatic chronological Google News RSS failover (newest-first, clean titles, Tier 1 Arctic Shift auto-recovery) in `scripts/fetch_feeds.py` + unit test (9/9 passing) + HTTP 5xx warning in `app/discovery.py`; deployed to GitHub Pages (30/34 Reddit feeds updating live immediately, 4 quiet micro-subs keeping cached XML).

## 6. Where to look (full docs)
- Mirror architecture, script behavior, and workflow jobs -> `HANDOFF.md` section "1. Architecture (GitHub Actions + GitHub Pages mirror)"
- Mirrored local news URLs and verified item/image counts -> `HANDOFF.md` section "2. Mirrored Local News Feeds (with article images)"
- Google News RSS links for Legacy.com obituaries and local events -> `HANDOFF.md` section "3. Non-Mirrored Feeds (Google News RSS)"
- Arctic Shift Reddit RSS pattern, 21 subreddits, and fallbacks -> `HANDOFF.md` section "4. Reddit RSS Workaround (Arctic Shift)"
- TownNews 429 and GitHub Pages troubleshooting -> `HANDOFF.md` section "5. Troubleshooting Notes"
- Windows desktop app architecture, launchers, and private local state -> `HANDOFF.md` section "6. Windows Desktop App (`RSS Feed Studio`)"
- Public Telegram channel RSS mirroring (`t.me/s/`) -> `HANDOFF.md` section "7. Public Telegram Channel Mirroring"
- Commands and agent rules -> `AGENTS.md` sections "Build, test and run" and "Project-specific rules"

## 7. Active tasks
- Find working Reddit RSS replacement for Inoreader and generate 21 subreddit links [DONE]
- Provide working Inoreader RSS feeds for `hjnews.com` (all, news, opinion, local-events), `cachevalleydaily.com`, and `legacy.com` obituaries [DONE]
- Build and deploy GitHub Actions + GitHub Pages mirror with article images for `hjnews.com` and `cachevalleydaily.com` [DONE]
- Move project to `E:\Projects\RSS Feeds` and add standard Handoff Tools docs [DONE]
- Build RSS Feed Studio Windows desktop app with Reddit post/subreddit support, Mirror Manager, and OPML export [DONE]
- Verify mirrored feed thumbnails and RSS Feed Studio UI inside Jeff's Inoreader & desktop session [DONE]
- Convert and replace all Reddit feeds in Inoreader `Pixel Phone` and `Pixel Watch` folders with GitHub Pages mirrors [DONE]
- Add public Telegram channel RSS support to mirror & app, mirror 13 Android app channels, and import all 71 app update feeds into Inoreader `Apps` folder [DONE]
