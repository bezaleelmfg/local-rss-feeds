"""Smart RSS feed discovery, Reddit/Arctic Shift converter, TownNews detector, and live feed verifier."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import html
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ATOM_NS = "http://www.w3.org/2005/Atom"
MEDIA_NS = "http://search.yahoo.com/mrss/"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"

COMMON_FEED_PATHS = [
    "/feed/",
    "/feed",
    "/rss.xml",
    "/rss",
    "/atom.xml",
    "/index.xml",
    "/feed.xml",
]


@dataclass
class PreviewItem:
    title: str
    link: str
    pub_date: str = ""
    author: str = ""
    excerpt: str = ""
    image: str = ""


@dataclass
class FeedCandidate:
    id: str
    title: str
    url: str
    kind: str  # reddit-posts, reddit-comments, native, townnews, youtube, github, google-news
    inoreader_url: str = ""
    description: str = ""
    recommended: bool = False
    verified: bool = False
    status_code: int = 0
    format: str = ""  # RSS 2.0, Atom, JSON Feed
    item_count: int = 0
    image_count: int = 0
    eu_geo_blocked: bool = False
    cloudflare: bool = False
    needs_mirror: bool = False
    suggested_mirror_file: str = ""
    warning: str = ""
    badges: list[str] = field(default_factory=list)
    preview: list[PreviewItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


class HeadFeedParser(HTMLParser):
    """Extract <link rel="alternate"> feeds, <title>, and YouTube/CMS hints from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.feeds: list[tuple[str, str, str]] = []  # (href, title, type)
        self.page_title: str = ""
        self._in_title = False
        self.canonical: str = ""
        self.channel_id: str = ""
        self.is_townnews = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "").strip()
            ltype = attr_map.get("type", "").lower()
            if "canonical" in rel and href:
                self.canonical = href
            if "alternate" in rel and href and any(
                t in ltype for t in ("rss+xml", "atom+xml", "feed+json", "application/xml", "text/xml")
            ):
                self.feeds.append((href, attr_map.get("title", "").strip(), ltype))
            if "bloximages" in href or "tncms" in href:
                self.is_townnews = True
        elif tag == "meta":
            itemprop = attr_map.get("itemprop", "").lower()
            content = attr_map.get("content", "").strip()
            if itemprop in ("channelid", "identifier") and content.startswith("UC"):
                self.channel_id = content
            if "bloximages" in content or "tncms" in content:
                self.is_townnews = True
        elif tag == "script":
            src = attr_map.get("src", "")
            if "tncms" in src or "bloximages" in src:
                self.is_townnews = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.page_title += data


def inoreader_subscribe_url(feed_url: str) -> str:
    return f"https://www.inoreader.com/?add_feed={urllib.parse.quote(feed_url, safe='')}"


def slugify_filename(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:48].strip("-")
    return f"{s or 'feed'}.xml"


def http_fetch(
    url: str,
    timeout: int = 15,
    accept: str = "*/*",
    max_bytes: int = 1_500_000,
) -> tuple[int, dict[str, str], bytes, str]:
    """Fetch URL via curl (HTTP/2 + clean TLS fingerprint) with urllib fallback.

    Returns (status_code, lowercased_headers, body_bytes, final_url).
    """
    curl_bin = shutil.which("curl.exe") or shutil.which("curl")
    if curl_bin:
        marker = b"__RSS_STUDIO_META__"
        cmd = [
            curl_bin,
            "-sS",
            "-L",
            "--max-redirs",
            "6",
            "--max-time",
            str(timeout),
            "-A",
            USER_AGENT,
            "-H",
            f"Accept: {accept}",
            "-H",
            "Accept-Language: en-US,en;q=0.9",
            "-D",
            "-",
            "-w",
            f"\n{marker.decode()}%{{http_code}}|%{{url_effective}}",
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
            raw = proc.stdout
            if marker in raw:
                payload, meta = raw.rsplit(marker, 1)
                meta_str = meta.decode("utf-8", errors="replace").strip()
                parts = meta_str.split("|", 1)
                code = int(parts[0]) if parts[0].isdigit() else 0
                final_url = parts[1].strip() if len(parts) > 1 else url

                # Split last HTTP header block from body (redirects produce multiple header blocks)
                headers: dict[str, str] = {}
                body = payload
                while body.startswith(b"HTTP/"):
                    sep = b"\r\n\r\n" if b"\r\n\r\n" in body else b"\n\n"
                    if sep not in body:
                        break
                    hdr_block, rest = body.split(sep, 1)
                    headers = {}
                    for line in hdr_block.decode("iso-8859-1", errors="replace").splitlines()[1:]:
                        if ":" in line:
                            k, v = line.split(":", 1)
                            headers[k.strip().lower()] = v.strip()
                    body = rest
                return code, headers, body[:max_bytes], final_url
        except Exception:
            pass

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, resp.read(max_bytes), resp.geturl()
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return exc.code, hdrs, b"", url
    except Exception:
        return 0, {}, b"", url


def strip_html(raw: str, max_len: int = 220) -> str:
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def extract_first_img(raw_html: str) -> str:
    if not raw_html:
        return ""
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_html, re.IGNORECASE)
    return html.unescape(m.group(1)) if m else ""


def parse_feed_xml(raw: bytes, max_preview: int = 6) -> tuple[bool, str, str, int, int, list[PreviewItem]]:
    """Parse RSS 2.0 or Atom XML.

    Returns (is_valid, format_name, channel_title, item_count, image_count, previews).
    """
    if not raw:
        return False, "", "", 0, 0, []
    # Trim leading whitespace / BOM
    cleaned = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    if not cleaned.startswith(b"<"):
        return False, "", "", 0, 0, []
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError:
        return False, "", "", 0, 0, []

    tag_lower = root.tag.lower()
    previews: list[PreviewItem] = []

    if tag_lower.endswith("rss") or root.find("channel") is not None:
        channel = root.find("channel")
        if channel is None:
            return False, "", "", 0, 0, []
        ch_title = (channel.findtext("title") or "").strip()
        items = channel.findall("item")
        img_count = 0
        for idx, item in enumerate(items):
            title = html.unescape((item.findtext("title") or "(Untitled)").strip())
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or item.findtext(f"{{{DC_NS}}}date") or "").strip()
            author = (item.findtext(f"{{{DC_NS}}}creator") or item.findtext("author") or "").strip()
            desc_raw = item.findtext(f"{{{CONTENT_NS}}}encoded") or item.findtext("description") or ""

            img = ""
            enc = item.find("enclosure")
            if enc is not None:
                enc_url = enc.attrib.get("url", "")
                enc_type = enc.attrib.get("type", "").lower()
                if enc_url and (enc_type.startswith("image/") or not enc_type):
                    img = enc_url
            if not img:
                mc = item.find(f"{{{MEDIA_NS}}}content")
                if mc is not None and mc.attrib.get("url"):
                    img = mc.attrib["url"]
            if not img:
                mt = item.find(f"{{{MEDIA_NS}}}thumbnail")
                if mt is not None and mt.attrib.get("url"):
                    img = mt.attrib["url"]
            if not img:
                img = extract_first_img(desc_raw)

            if img:
                img_count += 1
            if idx < max_preview:
                previews.append(
                    PreviewItem(
                        title=title,
                        link=link,
                        pub_date=pub_date,
                        author=author,
                        excerpt=strip_html(desc_raw),
                        image=img,
                    )
                )
        return True, "RSS 2.0", ch_title, len(items), img_count, previews

    if tag_lower.endswith("feed"):
        ns = f"{{{ATOM_NS}}}" if root.tag.startswith("{") else ""
        ch_title = (root.findtext(f"{ns}title") or "").strip()
        entries = root.findall(f"{ns}entry")
        img_count = 0
        for idx, entry in enumerate(entries):
            title = html.unescape((entry.findtext(f"{ns}title") or "(Untitled)").strip())
            link = ""
            for lk in entry.findall(f"{ns}link"):
                if lk.attrib.get("rel", "alternate") == "alternate" and lk.attrib.get("href"):
                    link = lk.attrib["href"]
                    break
            pub_date = (entry.findtext(f"{ns}published") or entry.findtext(f"{ns}updated") or "").strip()
            author = (entry.findtext(f"{ns}author/{ns}name") or "").strip()
            desc_raw = entry.findtext(f"{ns}content") or entry.findtext(f"{ns}summary") or ""
            img = ""
            mt = entry.find(f"{{{MEDIA_NS}}}group/{{{MEDIA_NS}}}thumbnail")
            if mt is None:
                mt = entry.find(f"{{{MEDIA_NS}}}thumbnail")
            if mt is not None and mt.attrib.get("url"):
                img = mt.attrib["url"]
            if not img:
                img = extract_first_img(desc_raw)
            if img:
                img_count += 1
            if idx < max_preview:
                previews.append(
                    PreviewItem(
                        title=title,
                        link=link,
                        pub_date=pub_date,
                        author=author,
                        excerpt=strip_html(desc_raw),
                        image=img,
                    )
                )
        return True, "Atom", ch_title, len(entries), img_count, previews

    return False, "", "", 0, 0, []


def verify_candidate(cand: FeedCandidate, timeout: int = 14) -> FeedCandidate:
    """Live-fetch and validate a FeedCandidate, populating counts, geo-block flags, and previews."""
    cand.inoreader_url = inoreader_subscribe_url(cand.url)

    if cand.kind == "telegram":
        from scripts.fetch_feeds import _extract_telegram_handle, parse_telegram_channel_html

        handle = _extract_telegram_handle(cand.url)
        code, _, body, _ = http_fetch(
            f"https://t.me/s/{handle}" if handle else cand.url,
            timeout=timeout,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        cand.status_code = code
        if code == 200 and body and handle:
            ch_title, posts = parse_telegram_channel_html(body.decode("utf-8", errors="ignore"), handle)
            if posts:
                cand.verified = True
                cand.format = "Telegram Channel"
                cand.item_count = len(posts)
                cand.image_count = sum(1 for p in posts if p["images"])
                if ch_title and ch_title != f"@{handle}":
                    cand.title = f"{ch_title} (Telegram)"
                cand.preview = [
                    PreviewItem(
                        title=p["title"],
                        link=p["link"],
                        pub_date=p["pub_dt"].strftime("%a, %d %b %Y %H:%M GMT"),
                        author=f"@{handle}",
                        excerpt=strip_html(p["body_html"]) or (", ".join(d[0] for d in p["docs"]) if p["docs"] else ""),
                        image=p["images"][0] if p["images"] else "",
                    )
                    for p in posts[:6]
                ]
                cand.badges.append("Verified Telegram")
                cand.badges.append(f"{len(posts)} posts")
                if cand.image_count:
                    cand.badges.append(f"{cand.image_count} images")
                cand.badges.append("Mirror → Free RSS")
                return cand
        cand.verified = False
        cand.warning = (
            "No public broadcast preview found on t.me/s/ — this looks like a Telegram group chat "
            "or private channel, which cannot be converted to RSS."
        )
        return cand

    code, headers, body, _ = http_fetch(
        cand.url,
        timeout=timeout,
        accept="application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    )
    cand.status_code = code

    vary = headers.get("vary", "").lower()
    server = headers.get("server", "").lower()
    if "x-ipcountry" in vary:
        cand.eu_geo_blocked = True
    if "cloudflare" in server or "cf-ray" in headers:
        cand.cloudflare = True
    if cand.kind == "townnews" or ("x-tncms" in headers):
        if cand.eu_geo_blocked or cand.cloudflare:
            cand.needs_mirror = True

    ok, fmt, ch_title, items, images, previews = parse_feed_xml(body)
    if code == 200 and ok:
        cand.verified = True
        cand.format = fmt
        cand.item_count = items
        cand.image_count = images
        cand.preview = previews
        if ch_title and cand.title in ("", "Auto-discovered Feed"):
            cand.title = ch_title
        cand.badges.append(f"Verified {fmt}")
        cand.badges.append(f"{items} items")
        if images > 0:
            cand.badges.append(f"{images} images")
        elif cand.kind == "google-news":
            cand.badges.append("Titles & links")
    else:
        cand.verified = False
        if code == 422:
            cand.warning = "Upstream timed out (HTTP 422) — try narrowing the date window."
        elif code == 429:
            cand.warning = "Rate-limited right now (HTTP 429) — wait a moment or mirror via GitHub Pages."
        elif code == 403:
            cand.warning = "Blocked by site firewall (HTTP 403)."
        elif code >= 500:
            cand.warning = f"Upstream server is temporarily down (HTTP {code}) — use the Google News Fallback or GitHub Mirror."
        elif code:
            cand.warning = f"Returned HTTP {code} (not valid RSS/Atom)."
        else:
            cand.warning = "Could not connect to feed URL."

    if cand.needs_mirror:
        cand.badges.append("EU Geo-Blocked → Mirror Recommended")
        if not cand.warning:
            cand.warning = (
                "This TownNews site checks visitor country (X-IPCountry) and typically blocks "
                "Inoreader's European crawlers. Click 'Add to GitHub Mirror' to serve it with embedded images."
            )
    return cand


def normalize_input_url(raw: str) -> str:
    s = raw.strip()
    if not s:
        return ""
    # Support shorthand r/subreddit, u/username, or @telegram_channel
    if re.fullmatch(r"r/[A-Za-z0-9_]+/?", s, re.IGNORECASE):
        return f"https://www.reddit.com/{s.strip('/')}/"
    if re.fullmatch(r"u/[A-Za-z0-9_-]+/?", s, re.IGNORECASE):
        user = s.split("/", 1)[1].strip("/")
        return f"https://www.reddit.com/user/{user}/"
    if re.fullmatch(r"@[A-Za-z0-9_]{3,64}", s):
        return f"https://t.me/s/{s[1:]}"
    if s.startswith("://"):
        s = "https" + s
    elif not re.match(r"^https?://", s, re.IGNORECASE):
        s = "https://" + s
    return s


def build_google_news_url(site_scope: str, when: str = "7d", query: str = "") -> str:
    parts = []
    if query:
        parts.append(query)
    parts.append(f"site:{site_scope}")
    if when and when != "any":
        parts.append(f"when:{when}")
    q = urllib.parse.quote_plus(" ".join(parts))
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def handle_reddit(url: str, options: dict[str, Any]) -> tuple[list[FeedCandidate], dict[str, Any]]:
    """Build Arctic Shift + Google News RSS candidates for any Reddit URL (subreddit, post, user, search)."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()

    # Resolve Reddit mobile share links (/r/.../s/...) or redd.it/<id>
    if host == "redd.it" or "/s/" in parsed.path:
        _, _, _, resolved = http_fetch(url, timeout=10)
        if resolved and "reddit.com" in resolved:
            url = resolved
            parsed = urllib.parse.urlparse(url)

    path = parsed.path.strip("/")
    qs = urllib.parse.parse_qs(parsed.query)
    default_after = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    after_date = options.get("reddit_after") or default_after
    limit = int(options.get("reddit_limit") or 25)
    gnews_when = options.get("google_when") or "7d"

    candidates: list[FeedCandidate] = []
    meta: dict[str, Any] = {"detected_platform": "Reddit (Native .rss shut down Nov 13, 2026)"}

    # 1) Specific Reddit post: /r/<sub>/comments/<id>/...
    m_post = re.match(r"^r/([^/]+)/comments/([a-z0-9]+)(?:/([^/]*))?", path, re.IGNORECASE)
    if m_post:
        sub, post_id, slug = m_post.group(1), m_post.group(2), m_post.group(3) or post_id
        pretty_slug = slug.replace("_", " ").strip().title()[:60]
        meta["reddit_type"] = "post"
        meta["subreddit"] = sub
        meta["post_id"] = post_id

        comments_url = (
            f"https://arctic-shift.photon-reddit.com/api/comments/search"
            f"?link_id={post_id}&sort=desc&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-post-comments",
                title=f"Comments on r/{sub} post ({pretty_slug})",
                url=comments_url,
                kind="reddit-comments",
                description="Tracks new comments on this specific Reddit post via Arctic Shift RSS.",
                recommended=True,
                suggested_mirror_file=slugify_filename(f"reddit-{sub}-{post_id}-comments"),
                badges=["Arctic Shift", "Post Comments"],
            )
        )

        sub_posts_url = (
            f"https://arctic-shift.photon-reddit.com/api/posts/search"
            f"?subreddit={urllib.parse.quote(sub)}&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-sub-posts",
                title=f"r/{sub} — New Posts (Arctic Shift)",
                url=sub_posts_url,
                kind="reddit-posts",
                description=f"Full post text & links for all new posts in r/{sub}.",
                suggested_mirror_file=slugify_filename(f"reddit-{sub}"),
                badges=["Arctic Shift", "Full Post Text"],
            )
        )

        candidates.append(
            FeedCandidate(
                id="reddit-gnews-fallback",
                title=f"r/{sub} — Google News Fallback",
                url=build_google_news_url(f"reddit.com/r/{sub}", when=gnews_when),
                kind="google-news",
                description="Backup feed if Arctic Shift is temporarily rate-limited.",
                suggested_mirror_file=slugify_filename(f"reddit-{sub}-gnews"),
                badges=["Google News"],
            )
        )
        return candidates, meta

    # 2) Subreddit search: /r/<sub>/search?q=...
    m_sub_search = re.match(r"^r/([^/]+)/search/?$", path, re.IGNORECASE)
    if m_sub_search and qs.get("q"):
        sub = m_sub_search.group(1)
        query = qs["q"][0].strip()
        meta["reddit_type"] = "search"
        meta["subreddit"] = sub
        meta["query"] = query

        search_url = (
            f"https://arctic-shift.photon-reddit.com/api/posts/search"
            f"?subreddit={urllib.parse.quote(sub)}&query={urllib.parse.quote_plus(query)}"
            f"&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-search",
                title=f'r/{sub} Search: "{query}" (Arctic Shift)',
                url=search_url,
                kind="reddit-posts",
                description=f'Posts matching "{query}" in r/{sub} with full body text.',
                recommended=True,
                badges=["Arctic Shift", "Search Feed"],
            )
        )
        candidates.append(
            FeedCandidate(
                id="reddit-search-gnews",
                title=f'r/{sub} Search: "{query}" (Google News)',
                url=build_google_news_url(f"reddit.com/r/{sub}", when=gnews_when, query=query),
                kind="google-news",
                description="Google News RSS backup for this subreddit search.",
                badges=["Google News"],
            )
        )
        return candidates, meta

    # 3) Subreddit: /r/<sub>[/new|/hot|/top]
    m_sub = re.match(r"^r/([^/]+)", path, re.IGNORECASE)
    if m_sub:
        sub = m_sub.group(1)
        meta["reddit_type"] = "subreddit"
        meta["subreddit"] = sub

        posts_url = (
            f"https://arctic-shift.photon-reddit.com/api/posts/search"
            f"?subreddit={urllib.parse.quote(sub)}&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-sub-posts",
                title=f"r/{sub} — Posts (Arctic Shift)",
                url=posts_url,
                kind="reddit-posts",
                description=f"Best drop-in replacement for r/{sub}. Includes full post body, author, and direct Reddit links.",
                recommended=True,
                suggested_mirror_file=slugify_filename(f"reddit-{sub}"),
                badges=["Arctic Shift", "Full Post Text"],
            )
        )

        comments_url = (
            f"https://arctic-shift.photon-reddit.com/api/comments/search"
            f"?subreddit={urllib.parse.quote(sub)}&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-sub-comments",
                title=f"r/{sub} — All Comments (Arctic Shift)",
                url=comments_url,
                kind="reddit-comments",
                description=f"Stream of new comments posted across r/{sub}.",
                suggested_mirror_file=slugify_filename(f"reddit-{sub}-comments"),
                badges=["Arctic Shift", "Comments"],
            )
        )

        candidates.append(
            FeedCandidate(
                id="reddit-gnews-fallback",
                title=f"r/{sub} — Google News Fallback",
                url=build_google_news_url(f"reddit.com/r/{sub}", when=gnews_when),
                kind="google-news",
                description="Backup feed (titles & links only) if Arctic Shift hits rate limits.",
                suggested_mirror_file=slugify_filename(f"reddit-{sub}-gnews"),
                badges=["Google News"],
            )
        )
        return candidates, meta

    # 4) User profile: /user/<name> or /u/<name>
    m_user = re.match(r"^(?:user|u)/([^/]+)", path, re.IGNORECASE)
    if m_user:
        user = m_user.group(1)
        meta["reddit_type"] = "user"
        meta["author"] = user

        user_posts = (
            f"https://arctic-shift.photon-reddit.com/api/posts/search"
            f"?author={urllib.parse.quote(user)}&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        user_comments = (
            f"https://arctic-shift.photon-reddit.com/api/comments/search"
            f"?author={urllib.parse.quote(user)}&sort=desc&after={after_date}&limit={limit}&format=rss"
        )
        candidates.append(
            FeedCandidate(
                id="reddit-user-posts",
                title=f"u/{user} — Posts (Arctic Shift)",
                url=user_posts,
                kind="reddit-posts",
                description=f"All new submissions by u/{user}.",
                recommended=True,
                badges=["Arctic Shift", "User Posts"],
            )
        )
        candidates.append(
            FeedCandidate(
                id="reddit-user-comments",
                title=f"u/{user} — Comments (Arctic Shift)",
                url=user_comments,
                kind="reddit-comments",
                description=f"All new comments by u/{user}.",
                badges=["Arctic Shift", "User Comments"],
            )
        )
        return candidates, meta

    # Generic reddit fallback
    candidates.append(
        FeedCandidate(
            id="reddit-gnews",
            title="Reddit — Google News RSS",
            url=build_google_news_url("reddit.com", when=gnews_when, query=qs.get("q", [""])[0]),
            kind="google-news",
            description="Google News RSS for this Reddit link.",
            recommended=True,
            badges=["Google News"],
        )
    )
    return candidates, meta


def discover_feeds(raw_url: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover and live-verify RSS/Atom feeds for any website or Reddit URL."""
    options = options or {}
    url = normalize_input_url(raw_url)
    if not url:
        return {"ok": False, "error": "Please enter a website or Reddit URL."}

    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    bare_host = host.removeprefix("www.")
    gnews_when = options.get("google_when") or "7d"
    townnews_limit = int(options.get("townnews_limit") or 50)
    verify = options.get("verify", True)

    candidates: list[FeedCandidate] = []
    meta: dict[str, Any] = {
        "input_url": url,
        "host": bare_host,
        "detected_platform": "Website",
        "eu_geo_blocked": False,
        "cloudflare": False,
    }

    # --- 1. Reddit special handling ---
    if bare_host == "reddit.com" or bare_host.endswith(".reddit.com") or bare_host == "redd.it":
        candidates, reddit_meta = handle_reddit(url, options)
        meta.update(reddit_meta)
    # --- 2. GitHub special handling ---
    elif bare_host == "github.com":
        m_gh = re.match(r"^/([^/]+)/([^/]+)", parsed.path)
        if m_gh:
            owner, repo = m_gh.group(1), m_gh.group(2).removesuffix(".git")
            meta["detected_platform"] = "GitHub Repository"
            candidates.append(
                FeedCandidate(
                    id="gh-releases",
                    title=f"{owner}/{repo} — Releases",
                    url=f"https://github.com/{owner}/{repo}/releases.atom",
                    kind="github",
                    description="Atom feed of official GitHub releases.",
                    recommended=True,
                    badges=["GitHub Native"],
                )
            )
            candidates.append(
                FeedCandidate(
                    id="gh-commits",
                    title=f"{owner}/{repo} — Commits",
                    url=f"https://github.com/{owner}/{repo}/commits.atom",
                    kind="github",
                    description="Atom feed of repository commits.",
                    badges=["GitHub Native"],
                )
            )
            candidates.append(
                FeedCandidate(
                    id="gh-tags",
                    title=f"{owner}/{repo} — Tags",
                    url=f"https://github.com/{owner}/{repo}/tags.atom",
                    kind="github",
                    description="Atom feed of Git tags.",
                    badges=["GitHub Native"],
                )
            )
    # --- 3. YouTube special handling ---
    elif bare_host in ("youtube.com", "m.youtube.com", "youtu.be"):
        meta["detected_platform"] = "YouTube"
        m_chan = re.search(r"/channel/(UC[A-Za-z0-9_-]+)", parsed.path)
        chan_id = m_chan.group(1) if m_chan else ""
        page_title = ""
        if not chan_id:
            code, _, body, _ = http_fetch(url, timeout=12)
            if code == 200 and body:
                text = body.decode("utf-8", errors="ignore")
                m_id = re.search(r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', text)
                if not m_id:
                    m_id = re.search(r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', text)
                if m_id:
                    chan_id = m_id.group(1)
                m_t = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
                if m_t:
                    page_title = html.unescape(m_t.group(1)).replace(" - YouTube", "").strip()
        if chan_id:
            candidates.append(
                FeedCandidate(
                    id="yt-channel",
                    title=f"{page_title or chan_id} — YouTube Videos",
                    url=f"https://www.youtube.com/feeds/videos.xml?channel_id={chan_id}",
                    kind="youtube",
                    description="Official YouTube channel Atom feed with video thumbnails.",
                    recommended=True,
                    badges=["YouTube Native"],
                )
            )
    # --- 3b. Telegram public broadcast channel handling ---
    elif bare_host in ("t.me", "telegram.me", "telegram.dog"):
        from scripts.fetch_feeds import _extract_telegram_handle

        handle = _extract_telegram_handle(url)
        meta["detected_platform"] = "Telegram Channel"
        if handle:
            preview_url = f"https://t.me/s/{handle}"
            candidates.append(
                FeedCandidate(
                    id="telegram-channel",
                    title=f"@{handle} (Telegram)",
                    url=preview_url,
                    kind="telegram",
                    description=(
                        "Public Telegram broadcast channel. Click 'Add to GitHub Mirror' to generate a free RSS 2.0 "
                        "feed with embedded images & APK attachments for any Inoreader plan (or add directly in Inoreader Pro)."
                    ),
                    recommended=True,
                    needs_mirror=True,
                    suggested_mirror_file=slugify_filename(f"tg-{handle}"),
                    badges=["Telegram Public Channel"],
                )
            )
    # --- 4. General website inspection (including direct RSS URLs & TownNews/BLOX) ---
    else:
        orig_origin = f"{parsed.scheme}://{parsed.netloc}"
        orig_section = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
        code, headers, body, final_url = http_fetch(url, timeout=14)
        final_parsed = urllib.parse.urlparse(final_url or url)
        final_bare_host = final_parsed.netloc.lower().removeprefix("www.")
        origin = f"{final_parsed.scheme}://{final_parsed.netloc}"
        redirected_cross_domain = bool(final_bare_host and final_bare_host != bare_host)

        vary = headers.get("vary", "").lower()
        server = headers.get("server", "").lower()
        eu_blocked = "x-ipcountry" in vary
        is_cf = "cloudflare" in server or "cf-ray" in headers
        is_townnews = "x-tncms" in headers

        meta["eu_geo_blocked"] = eu_blocked
        meta["cloudflare"] = is_cf

        # If a local paper section (e.g. hjnews.com/obituaries/) redirected off-site (e.g. to legacy.com),
        # or if a Legacy.com newspaper obituaries URL was pasted directly, probe the paper's native TownNews RSS!
        probe_townnews_origin = ""
        probe_townnews_section = ""
        probe_townnews_slug = ""
        if redirected_cross_domain and orig_section and orig_section not in ("search", "tncms"):
            probe_townnews_origin = orig_origin
            probe_townnews_section = orig_section
            probe_townnews_slug = bare_host.split(".")[0]
        elif bare_host == "legacy.com":
            m_leg = re.match(r"^/us/obituaries/([a-z0-9-]+)/?", parsed.path, re.IGNORECASE)
            if m_leg:
                paper_slug = m_leg.group(1).lower()
                probe_townnews_origin = f"https://www.{paper_slug}.com"
                probe_townnews_section = "obituaries"
                probe_townnews_slug = paper_slug

        if probe_townnews_origin and probe_townnews_section:
            tn_url = (
                f"{probe_townnews_origin}/search/?f=rss&t=article&c={urllib.parse.quote(probe_townnews_section)}"
                f"&l={townnews_limit}&s=start_time&sd=desc"
            )
            tcode, thdrs, tbody, _ = http_fetch(tn_url, timeout=10)
            if tcode == 200:
                tok, _, _, titems, _, _ = parse_feed_xml(tbody)
                if tok and titems > 0:
                    tn_eu = "x-ipcountry" in thdrs.get("vary", "").lower()
                    tn_cf = "cloudflare" in thdrs.get("server", "").lower() or "cf-ray" in thdrs
                    meta["detected_platform"] = "TownNews / BLOX CMS (Native RSS found despite redirect)"
                    meta["eu_geo_blocked"] = tn_eu
                    meta["cloudflare"] = tn_cf
                    candidates.append(
                        FeedCandidate(
                            id="townnews-redirect-native",
                            title=f"{probe_townnews_slug}.com — {probe_townnews_section.replace('-', ' ').title()} (Native with Images)",
                            url=tn_url,
                            kind="townnews",
                            description=(
                                f"Native TownNews RSS on {probe_townnews_slug}.com/{probe_townnews_section}/ "
                                "(includes portrait/article images & excerpts — bypasses Legacy.com)."
                            ),
                            recommended=True,
                            eu_geo_blocked=tn_eu,
                            cloudflare=tn_cf,
                            needs_mirror=tn_eu or tn_cf,
                            suggested_mirror_file=slugify_filename(f"{probe_townnews_slug}-{probe_townnews_section}"),
                            badges=["TownNews Native"],
                        )
                    )

        # Check if the pasted URL is ALREADY a valid RSS/Atom feed
        is_feed, fmt, ch_title, _, _, _ = parse_feed_xml(body)
        if code == 200 and is_feed:
            meta["detected_platform"] = f"Direct {fmt} Feed"
            candidates.append(
                FeedCandidate(
                    id="direct-feed",
                    title=ch_title or bare_host,
                    url=url,
                    kind="townnews" if is_townnews else "native",
                    description="This URL is already a valid feed.",
                    recommended=True,
                    eu_geo_blocked=eu_blocked,
                    cloudflare=is_cf,
                    needs_mirror=is_townnews and (eu_blocked or is_cf),
                    suggested_mirror_file=slugify_filename(f"{bare_host.split('.')[0]}-feed"),
                )
            )
        else:
            html_text = body.decode("utf-8", errors="ignore") if body else ""
            parser = HeadFeedParser()
            try:
                parser.feed(html_text[:300_000])
            except Exception:
                pass
            if parser.is_townnews or "bloximages" in html_text[:300_000]:
                is_townnews = True

            page_title = html.unescape(parser.page_title).strip()
            site_label = page_title.split("|")[-1].split("–")[-1].split("-")[-1].strip() or final_bare_host or bare_host
            site_slug = (final_bare_host or bare_host).split(".")[0]

            if is_townnews:
                meta["detected_platform"] = "TownNews / BLOX CMS"
                section = final_parsed.path.strip("/").split("/")[0] if final_parsed.path.strip("/") else ""
                if section and section not in ("search", "tncms"):
                    sec_url = (
                        f"{origin}/search/?f=rss&t=article&c={urllib.parse.quote(section)}"
                        f"&l={townnews_limit}&s=start_time&sd=desc"
                    )
                    candidates.append(
                        FeedCandidate(
                            id="townnews-section",
                            title=f"{site_label} — {section.replace('-', ' ').title()}",
                            url=sec_url,
                            kind="townnews",
                            description=f"Native TownNews RSS for /{section}/ (includes article images & excerpts).",
                            recommended=True,
                            eu_geo_blocked=eu_blocked,
                            cloudflare=is_cf,
                            needs_mirror=eu_blocked or is_cf,
                            suggested_mirror_file=slugify_filename(f"{site_slug}-{section}"),
                            badges=["TownNews Native"],
                        )
                    )
                sitewide_url = f"{origin}/search/?f=rss&t=article&l={townnews_limit}&s=start_time&sd=desc"
                candidates.append(
                    FeedCandidate(
                        id="townnews-all",
                        title=f"{site_label} — All Articles (Site-Wide)",
                        url=sitewide_url,
                        kind="townnews",
                        description="Native site-wide TownNews RSS across all sections (includes article images).",
                        recommended=not bool(section),
                        eu_geo_blocked=eu_blocked,
                        cloudflare=is_cf,
                        needs_mirror=eu_blocked or is_cf,
                        suggested_mirror_file=slugify_filename(f"{site_slug}-all"),
                        badges=["TownNews Native", "Site-Wide"],
                    )
                )
            elif not candidates:
                seen_urls: set[str] = set()
                for idx, (href, ftitle, _ftype) in enumerate(parser.feeds[:5]):
                    abs_url = urllib.parse.urljoin(final_url or url, href)
                    if abs_url in seen_urls:
                        continue
                    seen_urls.add(abs_url)
                    candidates.append(
                        FeedCandidate(
                            id=f"discovered-{idx}",
                            title=ftitle or f"{site_label} — Feed",
                            url=abs_url,
                            kind="native",
                            description="Auto-discovered from the website's HTML header.",
                            recommended=(idx == 0),
                            eu_geo_blocked=eu_blocked,
                            cloudflare=is_cf,
                            suggested_mirror_file=slugify_filename(f"{site_slug}-{idx or 'feed'}"),
                            badges=["Auto-Discovered"],
                        )
                    )

                # Probe common feed endpoints if nothing was advertised in <head>
                if not candidates:
                    def probe_path(p: str) -> FeedCandidate | None:
                        test_url = f"{origin}{p}"
                        pcode, phdrs, pbody, _ = http_fetch(test_url, timeout=8)
                        if pcode == 200:
                            ok, fmt, ctitle, _, _, _ = parse_feed_xml(pbody)
                            if ok:
                                return FeedCandidate(
                                    id=f"probed-{p.strip('/')}",
                                    title=ctitle or f"{site_label} ({p})",
                                    url=test_url,
                                    kind="native",
                                    description=f"Found by probing standard feed path {p}.",
                                    recommended=True,
                                    eu_geo_blocked="x-ipcountry" in phdrs.get("vary", "").lower(),
                                    cloudflare="cloudflare" in phdrs.get("server", "").lower(),
                                    suggested_mirror_file=slugify_filename(site_slug),
                                    badges=[f"Probed {fmt}"],
                                )
                        return None

                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                        for found in ex.map(probe_path, COMMON_FEED_PATHS):
                            if found:
                                candidates.append(found)
                                break

        # Always add Google News RSS fallback using the ACTUAL host matching each path
        gnews_host = final_bare_host or bare_host
        clean_path = final_parsed.path.strip("/")
        clean_path = re.sub(r"/(browse|index\.html?)$", "", clean_path, flags=re.IGNORECASE).strip("/")
        if clean_path and len(clean_path.split("/")) <= 3 and "." not in clean_path.split("/")[-1]:
            scope = f"{gnews_host}/{clean_path}"
            candidates.append(
                FeedCandidate(
                    id="gnews-section",
                    title=f"{scope} — Google News RSS",
                    url=build_google_news_url(scope, when=gnews_when),
                    kind="google-news",
                    description="Works directly in Inoreader (never geo-blocked). Titles & links only.",
                    recommended=(len(candidates) == 0),
                    badges=["Google News"],
                )
            )
        candidates.append(
            FeedCandidate(
                id="gnews-site",
                title=f"{bare_host} — Site-Wide Google News RSS",
                url=build_google_news_url(bare_host, when=gnews_when),
                kind="google-news",
                description="Site-wide Google News RSS fallback (never geo-blocked). Titles & links only.",
                recommended=(len(candidates) == 0),
                badges=["Google News", "Site-Wide"],
            )
        )

    # Ensure every candidate has a suggested mirror filename
    for c in candidates:
        if not c.suggested_mirror_file:
            c.suggested_mirror_file = slugify_filename(c.title or c.id)

    # Live-verify all candidates in parallel
    if verify and candidates:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(candidates))) as ex:
            candidates = list(ex.map(verify_candidate, candidates))
        # Prefer a verified candidate WITH items (> 0) as recommended
        if not any(c.recommended and c.verified and c.item_count > 0 for c in candidates):
            for c in candidates:
                c.recommended = False
            best = next((c for c in candidates if c.verified and c.item_count > 0), None) or next(
                (c for c in candidates if c.verified), None
            )
            if best:
                best.recommended = True
    else:
        for c in candidates:
            c.inoreader_url = inoreader_subscribe_url(c.url)

    return {
        "ok": True,
        "meta": meta,
        "candidates": [c.to_dict() for c in candidates],
        "checked_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def bulk_convert(raw_text: str, reddit_mode: str = "arctic-shift", after_date: str = "2026-11-01", limit: int = 25, google_when: str = "7d") -> list[dict[str, Any]]:
    """Convert pasted lines (subreddit lists, markdown links, or URLs) into Inoreader feed entries."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue

        # Extract subreddit from markdown like "[r/Android](https://www.reddit.com/r/Android) 3,207,346 members"
        m_sub = re.search(r"reddit\.com/r/([A-Za-z0-9_]+)(?:/comments/([a-z0-9]+))?", line, re.IGNORECASE)
        if not m_sub:
            m_short = re.search(r"\br/([A-Za-z0-9_]+)\b", line)
            if m_short:
                sub = m_short.group(1)
                post_id = None
            else:
                sub = None
                post_id = None
        else:
            sub = m_sub.group(1)
            post_id = m_sub.group(2)

        if sub:
            if post_id:
                feed_url = (
                    f"https://arctic-shift.photon-reddit.com/api/comments/search"
                    f"?link_id={post_id}&sort=desc&limit={limit}&format=rss"
                )
                title = f"r/{sub} post {post_id} comments"
                html_url = f"https://www.reddit.com/r/{sub}/comments/{post_id}/"
            elif reddit_mode == "google-news":
                feed_url = build_google_news_url(f"reddit.com/r/{sub}", when=google_when)
                title = f"r/{sub}"
                html_url = f"https://www.reddit.com/r/{sub}/"
            else:
                feed_url = (
                    f"https://arctic-shift.photon-reddit.com/api/posts/search"
                    f"?subreddit={urllib.parse.quote(sub)}&sort=desc&after={after_date}&limit={limit}&format=rss"
                )
                title = f"r/{sub}"
                html_url = f"https://www.reddit.com/r/{sub}/"
        else:
            # Extract URL from line
            m_url = re.search(r"https?://[^\s\)\]>\"']+", line)
            target = m_url.group(0) if m_url else normalize_input_url(line.split()[0])
            if not target:
                continue
            p = urllib.parse.urlparse(target)
            bare = p.netloc.lower().removeprefix("www.")
            if not bare or "." not in bare:
                continue
            clean_path = re.sub(r"/(browse|index\.html?)$", "", p.path.strip("/"), flags=re.IGNORECASE).strip("/")
            scope = f"{bare}/{clean_path}" if clean_path else bare
            feed_url = build_google_news_url(scope, when=google_when)
            title = scope
            html_url = target

        if feed_url in seen:
            continue
        seen.add(feed_url)
        results.append(
            {
                "title": title,
                "feed_url": feed_url,
                "html_url": html_url,
                "inoreader_url": inoreader_subscribe_url(feed_url),
            }
        )
    return results


def build_opml(items: list[dict[str, str]], folder_name: str = "RSS Feed Studio") -> str:
    """Generate a clean OPML 2.0 XML document ready for bulk import into Inoreader."""
    now = dt.datetime.now(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    outlines = []
    for it in items:
        t = html.escape(it.get("title") or it.get("feed_url") or "Feed", quote=True)
        u = html.escape(it["feed_url"], quote=True)
        h = html.escape(it.get("html_url") or it["feed_url"], quote=True)
        outlines.append(f'      <outline type="rss" text="{t}" title="{t}" xmlUrl="{u}" htmlUrl="{h}" />')
    joined = "\n".join(outlines)
    fname = html.escape(folder_name or "RSS Feed Studio", quote=True)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<opml version="2.0">\n'
        "  <head>\n"
        f"    <title>{fname}</title>\n"
        f"    <dateCreated>{now}</dateCreated>\n"
        "  </head>\n"
        "  <body>\n"
        f'    <outline text="{fname}" title="{fname}">\n'
        f"{joined}\n"
        "    </outline>\n"
        "  </body>\n"
        "</opml>\n"
    )
