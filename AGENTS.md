# AGENTS.md - RSS Feeds

Instructions for ANY AI agent or developer working in this folder (Claude, Antigravity, Ollama-based tools, others).
This file is the single source of truth. Tool-specific files (CLAUDE.md) only point here. Created 2026-12-08.

## Start here
1. Read `HANDOFF-BRIEF.md` first: the short current state, open items and hard rules. Read `HANDOFF.md` and
   `README.md` only for the part the brief points to.
2. This folder IS the project (`E:\Projects\RSS Feeds`). Work here whatever tool you are. Do not copy the project elsewhere or
   create tool-named duplicates; the project is referenced by its name, not by which AI worked on it.

## Rules for every agent
- Before you stop, if anything changed: update `HANDOFF-BRIEF.md` (current state, open items, recent changes; every active
  task ends `[DONE]` or `[BLOCKED: reason]`). Keep it under about 4,000 tokens. Update `HANDOFF.md` when details changed.
- If you changed Hard rules (brief section 3) or Active tasks (section 7), show Jeff what changed before you finish
  (`powershell -File "E:\Projects\Handoff Tools\Show-BriefDiff.ps1" -Brief "E:\Projects\RSS Feeds\HANDOFF-BRIEF.md"`) and wait for a yes;
  then run it again with `-Approve`. Date, state and recent-changes edits need no approval. Unattended: say what you changed
  and leave it unapproved.
- Never put secrets (passwords, tokens, API keys, private keys) in files or commits. Say where a secret lives instead.
- Commit with a clear message and push to `origin` (GitHub) when a unit of work is done. Never force-push.
- If you are unsure whether something is safe to change, say so and ask rather than guess.

## Build, test and run
- No compiled build. Python 3 standard library only (`scripts/fetch_feeds.py` and `app/`).
- Launch Windows desktop app: double-click `Launch-RSSFeedStudio.vbs` (or Desktop/Start Menu shortcut `RSS Feed Studio`), or run `python app/server.py`.
- Recreate shortcuts: `powershell -File Create-DesktopShortcut.ps1`
- Run unit tests: `python -m unittest discover -s tests -v`
- Test single mirrored feed locally: `python scripts/fetch_feeds.py --only hjnews-all.xml --out-dir public`
- Test all mirrored feeds locally: `python scripts/fetch_feeds.py` (writes to `public/`, git-ignored).
- Trigger GitHub Actions manually: `gh workflow run update-feeds.yml --repo bezaleelmfg/local-rss-feeds`
- Check recent runs: `gh run list --repo bezaleelmfg/local-rss-feeds --limit 5`
- Verify live status page: `curl -sS https://bezaleelmfg.github.io/local-rss-feeds/`
- Validate handoff brief after edits: `powershell -File "E:\Projects\Handoff Tools\Test-AllBriefs.ps1" -Name "RSS Feeds" -Suggest`

## Project-specific rules
- **Public repository exception:** Unlike Jeff's other repos, `bezaleelmfg/local-rss-feeds` is intentionally **PUBLIC** so free GitHub Pages can serve the mirrored RSS `.xml` files directly to Inoreader and GitHub Actions gets unlimited minutes. Never put private data, credentials, personal notes, internal IPs, or tokens in any file or commit in this repo.
- **Matrix fetch + `curl` HTTP/2:** `hjnews.com` and `cachevalleydaily.com` run on TownNews/BLOX CMS (and Cloudflare) and return HTTP 429 when multiple requests hit from the same Azure/GitHub runner IP or with Python `urllib`'s TLS fingerprint. Keep each feed fetching in its own parallel matrix job using `curl` (HTTP/2) with retry/backoff.
- **Cached fallback:** Always preserve the last published `.xml` from `https://bezaleelmfg.github.io/local-rss-feeds/<file>` when an upstream fetch fails transiently so Inoreader never receives a 404 or empty feed.
- **Article images:** Keep `<enclosure>`, add `<media:content medium="image">`, and prepend `<p><img src="..." /></p>` into `<description>` so Inoreader displays thumbnails in Card, Magazine, List, and article views.
- **Exact section filters on TownNews:** Prefer exact `c=opinion` / `c=news` over wildcard `c=opinion*` when possible (wildcards hit slower uncached search paths and trip rate limits more easily).
- Say plainly what was tested and what was not (e.g., verifying XML via `curl` is not the same as checking rendering inside Jeff's Inoreader account).
