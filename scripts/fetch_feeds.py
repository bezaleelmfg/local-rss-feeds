#!/usr/bin/env python3
"""Fetch RSS feeds and publish them with embedded article images (including og:image fallback) for Inoreader."""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import datetime as dt
import email.utils
import html
import io
import json
import mimetypes
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "feeds.json"
OUT_DIR = ROOT / "public"

ATOM_NS = "http://www.w3.org/2005/Atom"
MEDIA_NS = "http://search.yahoo.com/mrss/"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"

ET.register_namespace("atom", ATOM_NS)
ET.register_namespace("media", MEDIA_NS)
ET.register_namespace("dc", DC_NS)
ET.register_namespace("content", CONTENT_NS)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

HTML_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
HOMELAB_CACHE_RELEASE_URL = (
    "https://github.com/bezaleelmfg/local-rss-feeds/releases/download/homelab-cache/reddit-feeds-latest.tar.gz"
)


def _fetch_once(url: str, timeout: int = 25, accept: str = HEADERS["Accept"], max_bytes: int | None = None) -> tuple[int, bytes]:
    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if curl_bin:
        cmd = [
            curl_bin,
            "-sS",
            "-L",
            "--max-redirs",
            "5",
            "--max-time",
            str(timeout),
            "-A",
            HEADERS["User-Agent"],
            "-H",
            f"Accept: {accept}",
            "-H",
            f"Accept-Language: {HEADERS['Accept-Language']}",
            "-w",
            "\n%{http_code}",
            url,
        ]
        res = subprocess.run(cmd, capture_output=True)
        if res.returncode == 0 and b"\n" in res.stdout:
            body, code_bytes = res.stdout.rsplit(b"\n", 1)
            try:
                code = int(code_bytes.strip())
                if max_bytes is not None:
                    body = body[:max_bytes]
                return code, body
            except ValueError:
                pass
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": HEADERS["User-Agent"],
            "Accept": accept,
            "Accept-Language": HEADERS["Accept-Language"],
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes) if max_bytes else resp.read()
            return resp.status, data
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception:
        return 0, b""


def fetch_bytes(url: str, timeout: int = 25, retries: int = 3, accept: str = HEADERS["Accept"]) -> bytes:
    last_code = 0
    for attempt in range(retries):
        code, body = _fetch_once(url, timeout=timeout, accept=accept)
        if code == 200 and body:
            return body
        last_code = code
        if code in (422, 429, 500, 502, 503, 504) and attempt + 1 < retries:
            wait = 20 * (attempt + 1)
            print(f"  HTTP {code} for {url}; retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)
            continue
        raise urllib.error.HTTPError(url, code, f"HTTP {code}", {}, None)
    raise urllib.error.HTTPError(url, last_code, f"HTTP {last_code}", {}, None)


def _extract_img_from_html_snippet(snippet: str) -> str:
    if not snippet:
        return ""
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', snippet, re.IGNORECASE)
    if m:
        return html.unescape(m.group(1)).strip()
    # Also detect direct image links in Reddit/Arctic Shift posts (e.g. i.redd.it, i.imgur.com)
    m2 = re.search(
        r'https?://(?:i\.redd\.it|preview\.redd\.it|i\.imgur\.com)/[^\s"\'<>]+\.(?:jpe?g|png|gif|webp)(?:\?[^\s"\'<>]*)?',
        snippet,
        re.IGNORECASE,
    )
    return html.unescape(m2.group(0)).strip() if m2 else ""


def _refresh_arctic_shift_after(url: str, days: int = 7) -> str:
    """Keep Arctic Shift `after=YYYY-MM-DD` bounded so busy subreddits don't 422 timeout."""
    parsed = urllib.parse.urlparse(url)
    if "arctic-shift.photon-reddit.com" not in parsed.netloc.lower():
        return url
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if "after" not in qs:
        return url
    fresh = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    qs["after"] = [fresh]
    new_query = urllib.parse.urlencode(qs, doseq=True)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))


def _is_arctic_shift_posts_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return (
        "arctic-shift.photon-reddit.com" in parsed.netloc.lower()
        and "/api/posts/search" in parsed.path.lower()
    )


def _to_arctic_shift_json_url(url: str, days: int = 7) -> str:
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    qs.pop("format", None)
    if "after" in qs:
        qs["after"] = [(dt.date.today() - dt.timedelta(days=days)).isoformat()]
    new_query = urllib.parse.urlencode(qs, doseq=True)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))


def _extract_arctic_shift_subreddit(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    return (qs.get("subreddit") or [""])[0].strip()


def _parse_pubdate_ts(pub_str: str) -> float:
    if not pub_str:
        return 0.0
    try:
        parsed = email.utils.parsedate_to_datetime(pub_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    except Exception:
        return 0.0


def _decode_google_news_url(gnews_url: str) -> str:
    """Decode a news.google.com/rss/articles/... redirect URL into the direct destination URL."""
    if not gnews_url or "news.google.com" not in gnews_url.lower():
        return gnews_url
    path_seg = urllib.parse.urlparse(gnews_url).path.rsplit("/", 1)[-1]
    if not path_seg:
        return ""

    # 1. Legacy base64-encoded protobuf URL
    padded = path_seg + "=" * (-len(path_seg) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded)
        m = re.search(rb"https?://(?:www\.|old\.)?reddit\.com/[^\x00-\x1f\x7f-\xff\s\"'<>]+", raw)
        if m:
            return m.group(0).decode("utf-8", "ignore")
    except Exception:
        pass

    # 2. Modern AU_yqL format: fetch splash attributes and resolve via batchexecute Fbv4je
    code, body = _fetch_once(gnews_url, timeout=12, accept=HTML_ACCEPT)
    if code != 200 or not body:
        return ""
    page = body.decode("utf-8", errors="ignore")
    m_sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    m_ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if not (m_sg and m_ts):
        return ""

    try:
        ts_int = int(m_ts.group(1))
    except ValueError:
        return ""

    payload = [
        "garturlreq",
        [
            ["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
            "X",
            "X",
            1,
            [1, 1, 1],
            1,
            1,
            None,
            0,
            0,
            None,
            0,
        ],
        path_seg,
        ts_int,
        m_sg.group(1),
    ]
    f_req = json.dumps([[["Fbv4je", json.dumps(payload), None, "generic"]]])
    post_data = urllib.parse.urlencode({"f.req": f_req}).encode("utf-8")
    req = urllib.request.Request(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        data=post_data,
        headers={
            "User-Agent": HEADERS["User-Agent"],
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            resp_text = resp.read().decode("utf-8", errors="ignore")
        m_u = re.search(r'https://(?:www\.|old\.)?reddit\.com/[^\\"\s<>]+', resp_text)
        return html.unescape(m_u.group(0)) if m_u else ""
    except Exception:
        return ""


def _parse_reddit_embed_html(html_text: str) -> dict:
    """Extract OP/gallery images, author, and post body HTML from embed.reddit.com HTML."""
    images: list[str] = []
    seen: set[str] = set()
    for im in re.findall(r"<img\b[^>]+>", html_text, re.IGNORECASE):
        low = im.lower()
        if (
            'alt="media error"' in low
            or 'alt="subreddit icon"' in low
            or "rounded-full" in low
            or "snoovatar" in low
            or "award_images" in low
        ):
            continue
        m_src = re.search(r'src=["\']([^"\']+)["\']', im, re.IGNORECASE)
        if not m_src:
            continue
        src = html.unescape(m_src.group(1)).strip()
        if not src.startswith(("http://", "https://")):
            continue
        if any(
            host in src.lower()
            for host in ("preview.redd.it/", "i.redd.it/", "external-preview.redd.it/", "i.imgur.com/")
        ):
            if src not in seen:
                seen.add(src)
                images.append(src)

    author = ""
    m_auth = re.search(r'href="https://www\.reddit\.com/user/([^/"?]+)', html_text)
    if m_auth:
        author = html.unescape(m_auth.group(1)).strip()

    body_html = _extract_balanced_div_inner(
        html_text,
        r'<div[^>]*id="t3_[^"]*-post-rtjson-content"[^>]*>',
    ).strip()

    return {"images": images, "author": author, "body_html": body_html}


def _fetch_reddit_embed(reddit_url: str) -> dict:
    """Fetch public embed.reddit.com markup for a Reddit post URL."""
    parsed = urllib.parse.urlparse(reddit_url)
    if "reddit.com" not in parsed.netloc.lower() or "/comments/" not in parsed.path.lower():
        return {"images": [], "author": "", "body_html": ""}
    embed_url = f"https://embed.reddit.com{parsed.path}"
    code, body = _fetch_once(embed_url, timeout=12, accept=HTML_ACCEPT)
    if code != 200 or not body:
        return {"images": [], "author": "", "body_html": ""}
    return _parse_reddit_embed_html(body.decode("utf-8", errors="ignore"))


def load_cached_reddit_items(self_url: str, local_path: pathlib.Path | None = None) -> dict[str, dict]:
    """Load already-decoded/enriched Reddit items from local file or previously published XML keyed by guid."""
    cached: dict[str, dict] = {}
    body = b""
    if local_path is not None and local_path.exists():
        try:
            body = local_path.read_bytes()
        except Exception:
            body = b""
    if not body:
        code, fetched = _fetch_once(self_url, timeout=12)
        if code == 200 and fetched:
            body = fetched
    if not body:
        return cached
    try:
        root = ET.fromstring(body)
        channel = root.find("channel")
        if channel is None:
            return cached
        for item in channel.findall("item"):
            guid = (item.findtext("guid") or "").strip()
            link = (item.findtext("link") or "").strip()
            # Only reuse items that were decoded AND enriched with embed data (author or image)
            if not guid or "reddit.com/" not in link.lower():
                continue
            desc = (item.findtext("description") or "").strip()
            author = (item.findtext(f"{{{DC_NS}}}creator") or "").strip()
            lead_img = ""
            enc = item.find("enclosure")
            if enc is not None and enc.attrib.get("url"):
                lead_img = enc.attrib["url"].strip()
            if not author and not lead_img:
                continue
            cached[guid] = {
                "link": link,
                "description": desc,
                "author": author,
                "lead_image": lead_img,
            }
    except Exception:
        pass
    return cached


def extract_feed_from_cache_tarball(
    tar_bytes: bytes, filename: str, max_age_hours: float = 4.0
) -> tuple[bytes, int, int] | None:
    """Extract a single validated feed XML from a homelab-cache tarball if still fresh."""
    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            meta_member = tf.getmember("meta.json")
            meta_f = tf.extractfile(meta_member)
            if meta_f is None:
                return None
            meta = json.loads(meta_f.read().decode("utf-8"))
            gen_iso = meta.get("generated_at_utc") or ""
            gen_dt = dt.datetime.fromisoformat(gen_iso.replace("Z", "+00:00"))
            if gen_dt.tzinfo is None:
                gen_dt = gen_dt.replace(tzinfo=dt.timezone.utc)
            age_hours = (dt.datetime.now(dt.timezone.utc) - gen_dt).total_seconds() / 3600.0
            if age_hours > max_age_hours or age_hours < -1.0:
                return None
            feed_f = tf.extractfile(tf.getmember(filename))
            if feed_f is None:
                return None
            xml_bytes = feed_f.read()
        root = ET.fromstring(xml_bytes)
        items = root.findall(".//item")
        if not items:
            return None
        imgs = sum(1 for it in items if it.find("enclosure") is not None)
        return xml_bytes, len(items), imgs
    except Exception:
        return None


def fetch_reddit_from_homelab_cache(filename: str) -> tuple[bytes, int, int] | None:
    """Fetch a pre-enriched Reddit XML (with OP images) from the homelab-cache GitHub Release."""
    code, body = _fetch_once(HOMELAB_CACHE_RELEASE_URL, timeout=15, accept="*/*")
    if code != 200 or not body:
        return None
    return extract_feed_from_cache_tarball(body, filename)


def upload_homelab_cache_tarball(
    out_dir: pathlib.Path,
    repo: str,
    tag: str = "homelab-cache",
    asset_name: str = "reddit-feeds-latest.tar.gz",
) -> bool:
    """Pack generated reddit-*.xml feeds into a tarball and upload to a GitHub Release asset."""
    xml_files = sorted(out_dir.glob("reddit-*.xml"))
    if not xml_files:
        print("[ERR] No reddit-*.xml files found to bundle.", file=sys.stderr)
        return False

    meta = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "feed_count": len(xml_files),
    }
    tar_path = out_dir / asset_name
    with tarfile.open(tar_path, "w:gz") as tf:
        meta_bytes = json.dumps(meta, indent=2).encode("utf-8")
        ti = tarfile.TarInfo(name="meta.json")
        ti.size = len(meta_bytes)
        ti.mtime = int(time.time())
        tf.addfile(ti, io.BytesIO(meta_bytes))
        for xf in xml_files:
            tf.add(xf, arcname=xf.name)

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        print(
            f"[INFO] Wrote {tar_path} ({len(xml_files)} feeds); set GITHUB_TOKEN to upload to {repo} release '{tag}'.",
            file=sys.stderr,
        )
        return False

    api_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "local-rss-feeds-homelab/1.0",
    }

    def gh_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        hdrs = dict(api_headers)
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw.decode("utf-8")) if raw else {})
        except urllib.error.HTTPError as exc:
            return exc.code, {}

    rel_url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    code, rel = gh_json(rel_url)
    if code == 404:
        code, rel = gh_json(
            f"https://api.github.com/repos/{repo}/releases",
            method="POST",
            payload={
                "tag_name": tag,
                "name": "Homelab Reddit Feed Cache",
                "body": "Automated cache of Reddit RSS feeds with OP images fetched from a non-datacenter ISP.",
                "prerelease": True,
            },
        )
    if code not in (200, 201) or not rel.get("id"):
        print(f"[ERR] Could not get/create release '{tag}' (HTTP {code})", file=sys.stderr)
        return False

    # Delete existing asset with same name before re-uploading
    for asset in rel.get("assets") or []:
        if asset.get("name") == asset_name and asset.get("id"):
            gh_json(
                f"https://api.github.com/repos/{repo}/releases/assets/{asset['id']}",
                method="DELETE",
            )

    tar_bytes = tar_path.read_bytes()
    upload_url = f"https://uploads.github.com/repos/{repo}/releases/{rel['id']}/assets?name={urllib.parse.quote(asset_name)}"
    up_hdrs = dict(api_headers)
    up_hdrs["Content-Type"] = "application/gzip"
    up_req = urllib.request.Request(upload_url, data=tar_bytes, headers=up_hdrs, method="POST")
    try:
        with urllib.request.urlopen(up_req, timeout=30) as resp:
            if resp.status in (200, 201):
                print(f"[OK] Uploaded {asset_name} ({len(tar_bytes)} bytes, {len(xml_files)} feeds) to {repo}@{tag}")
                return True
    except urllib.error.HTTPError as exc:
        print(f"[ERR] Release asset upload failed (HTTP {exc.code})", file=sys.stderr)
    except Exception as exc:
        print(f"[ERR] Release asset upload failed: {exc}", file=sys.stderr)
    return False


def build_rss_from_google_news_reddit(
    raw_xml: bytes,
    self_url: str,
    feed_title: str,
    subreddit: str,
    max_items: int = 35,
    enrich_embeds: bool = False,
    cached_items: dict[str, dict] | None = None,
) -> tuple[bytes, int, int]:
    """Normalize Google News RSS for a subreddit: sort newest-first, clean titles, and enrich OP images via embed.reddit.com."""
    root = ET.fromstring(raw_xml)
    src_channel = root.find("channel")
    if src_channel is None:
        raise ValueError("Google News RSS is missing <channel>")

    raw_items = src_channel.findall("item")
    if not raw_items:
        return b"", 0, 0

    # Google News returns items ranked by relevance; sort strictly newest-first for RSS readers.
    sorted_items = sorted(
        raw_items,
        key=lambda it: _parse_pubdate_ts((it.findtext("pubDate") or "").strip()),
        reverse=True,
    )[:max_items]

    cached_items = cached_items or {}
    enriched_map: dict[int, dict] = {}
    if enrich_embeds:
        to_resolve: list[tuple[int, str]] = []
        for idx, src_item in enumerate(sorted_items):
            link = (src_item.findtext("link") or "").strip()
            guid_el = src_item.find("guid")
            guid_text = (guid_el.text or link).strip() if guid_el is not None else link
            if guid_text in cached_items:
                enriched_map[idx] = {"cached": cached_items[guid_text]}
            elif link:
                to_resolve.append((idx, link))

        def _enrich_one(pair: tuple[int, str]) -> tuple[int, dict]:
            i, g_link = pair
            real_url = _decode_google_news_url(g_link)
            if not real_url:
                return i, {}
            time.sleep(0.25)
            info = _fetch_reddit_embed(real_url)
            info["reddit_url"] = real_url
            return i, info

        if to_resolve:
            # Cap per-feed embed lookups per run so cold-start bursts stay under Reddit's rolling rate limit;
            # subsequent 30-min runs reuse cached items and fill any remaining posts automatically.
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                for idx, res in ex.map(_enrich_one, to_resolve[:15]):
                    if res:
                        enriched_map[idx] = res

    channel_link = f"https://www.reddit.com/r/{subreddit}/" if subreddit else "https://www.reddit.com/"
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = feed_title
    ET.SubElement(channel, "link").text = channel_link
    ET.SubElement(channel, "description").text = f"{feed_title} (via Google News + Reddit Embed)"
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        {"href": self_url, "rel": "self", "type": "application/rss+xml"},
    )

    image_count = 0
    for idx, src_item in enumerate(sorted_items):
        raw_title = (src_item.findtext("title") or "(Untitled)").strip()
        clean_title = re.sub(r"\s*[-–|]\s*Reddit\s*$", "", raw_title, flags=re.IGNORECASE).strip() or raw_title
        link = (src_item.findtext("link") or "").strip()
        guid_el = src_item.find("guid")
        guid_text = (guid_el.text or link).strip() if guid_el is not None else link
        guid_perma = guid_el.attrib.get("isPermaLink", "false") if guid_el is not None else "true"
        pub_date = (src_item.findtext("pubDate") or "").strip()
        desc = (src_item.findtext("description") or "").strip()

        enr = enriched_map.get(idx) or {}
        final_link = link
        author = ""
        lead_img = ""

        if "cached" in enr:
            c = enr["cached"]
            final_link = c["link"]
            full_desc = c["description"]
            author = c["author"]
            lead_img = c["lead_image"]
        elif enr.get("reddit_url"):
            final_link = enr["reddit_url"]
            imgs = enr.get("images") or []
            body_html = (enr.get("body_html") or "").strip()
            raw_author = (enr.get("author") or "").strip()
            author = f"u/{raw_author}" if raw_author else ""
            parts: list[str] = []
            for img_u in imgs:
                parts.append(f'<p><img src="{html.escape(img_u, quote=True)}" alt="" /></p>')
            if body_html:
                parts.append(f"<div>{body_html}</div>")
            meta_bits = []
            if author:
                meta_bits.append(html.escape(author))
            meta_bits.append(f'<a href="{html.escape(final_link, quote=True)}">View comments on Reddit</a>')
            parts.append(f'<p><small>{" &bull; ".join(meta_bits)}</small></p>')
            full_desc = "\n".join(parts)
            if imgs:
                lead_img = imgs[0]
        else:
            note = (
                f'<p><small>r/{html.escape(subreddit)} &bull; via Google News RSS '
                f"(Arctic Shift temporarily offline)</small></p>"
            )
            full_desc = f"{desc}\n{note}" if desc else note

        item = ET.SubElement(channel, "item")
        g = ET.SubElement(item, "guid", {"isPermaLink": guid_perma})
        g.text = guid_text
        ET.SubElement(item, "title").text = clean_title
        ET.SubElement(item, "link").text = final_link
        ET.SubElement(item, "description").text = full_desc
        if author:
            ET.SubElement(item, f"{{{DC_NS}}}creator").text = author
        if pub_date:
            ET.SubElement(item, "pubDate").text = pub_date
        if subreddit:
            ET.SubElement(item, "category").text = subreddit
        if lead_img:
            image_count += 1
            ET.SubElement(
                item,
                "enclosure",
                {"url": lead_img, "type": _guess_image_mime(lead_img), "length": "0"},
            )
            ET.SubElement(
                item,
                f"{{{MEDIA_NS}}}content",
                {"url": lead_img, "medium": "image"},
            )

    xml_out = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_out, len(sorted_items), image_count


def fetch_reddit_via_google_news(
    subreddit: str,
    self_url: str,
    feed_title: str,
    local_cache_path: pathlib.Path | None = None,
) -> tuple[bytes, int, int]:
    """Fetch a subreddit's recent posts via Google News RSS + Reddit Embed OP images, widening lookback for quieter subs."""
    cached_items = load_cached_reddit_items(self_url, local_path=local_cache_path)
    best_raw = b""
    best_count = 0
    for when in ("7d", "30d", "any"):
        q = f"site:reddit.com/r/{subreddit}" + (f" when:{when}" if when != "any" else "")
        gnews_url = (
            f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(q)}"
            "&hl=en-US&gl=US&ceid=US:en"
        )
        raw = b""
        for attempt in range(2):
            code, body = _fetch_once(gnews_url, timeout=15)
            if code == 200 and body and b"<rss" in body[:500].lower():
                raw = body
                break
            if attempt == 0:
                time.sleep(3)
        if not raw:
            continue
        try:
            _, count, _ = build_rss_from_google_news_reddit(raw, self_url, feed_title, subreddit, enrich_embeds=False)
        except Exception:
            continue
        if count > best_count:
            best_raw = raw
            best_count = count
        if best_count >= 5:
            break
        time.sleep(1)

    if best_count == 0 or not best_raw:
        raise RuntimeError(f"Google News RSS returned 0 items for r/{subreddit}")
    return build_rss_from_google_news_reddit(
        best_raw,
        self_url,
        feed_title,
        subreddit,
        enrich_embeds=True,
        cached_items=cached_items,
    )


def _extract_reddit_post_images(post: dict) -> list[str]:
    """Extract all OP image URLs from an Arctic Shift Reddit post JSON object."""
    images: list[str] = []
    seen: set[str] = set()

    def add(u: str) -> None:
        if not u:
            return
        u = html.unescape(u).strip()
        if not u.startswith(("http://", "https://")) or u in seen:
            return
        seen.add(u)
        images.append(u)

    def mime_to_ext(mime: str) -> str:
        m = (mime or "").lower()
        if "png" in m:
            return "png"
        if "gif" in m:
            return "gif"
        if "webp" in m:
            return "webp"
        return "jpg"

    def collect_from(obj: dict) -> None:
        # 1. Direct image post URL
        for key in ("url_overridden_by_dest", "url"):
            u = (obj.get(key) or "").strip()
            if u and re.search(
                r"(?:^https?://(?:i\.redd\.it|i\.imgur\.com)/|\.(?:jpe?g|png|gif|webp)(?:\?|$))",
                u,
                re.IGNORECASE,
            ):
                add(u)

        # 2. Gallery posts (ordered by gallery_data.items) and inline media_metadata
        meta = obj.get("media_metadata") or {}
        if isinstance(meta, dict) and meta:
            ordered_ids: list[str] = []
            gd = obj.get("gallery_data") or {}
            if isinstance(gd, dict):
                for entry in gd.get("items") or []:
                    mid = entry.get("media_id")
                    if mid and mid in meta:
                        ordered_ids.append(mid)
            for mid in meta.keys():
                if mid not in ordered_ids:
                    ordered_ids.append(mid)

            for mid in ordered_ids:
                info = meta.get(mid) or {}
                if not isinstance(info, dict) or info.get("status") == "failed":
                    continue
                if info.get("e") == "Image" and info.get("m"):
                    # Direct i.redd.it URL doesn't expire and loads reliably in Inoreader
                    add(f"https://i.redd.it/{mid}.{mime_to_ext(info.get('m', ''))}")
                else:
                    s = info.get("s") or {}
                    if isinstance(s, dict) and (s.get("u") or s.get("gif")):
                        add(s.get("u") or s.get("gif"))

        # 3. Reddit preview image (for videos, link previews, etc.)
        if not images:
            prev = obj.get("preview") or {}
            if isinstance(prev, dict):
                for pimg in prev.get("images") or []:
                    src = (pimg.get("source") or {}).get("url")
                    if src:
                        add(src)
                        break

        # 4. Fallback thumbnail if HTTP URL
        if not images:
            thumb = (obj.get("thumbnail") or "").strip()
            if thumb.startswith(("http://", "https://")):
                add(thumb)

    collect_from(post)
    # 5. Crosspost parent images if outer post had none
    if not images:
        xp = post.get("crosspost_parent_list") or []
        if isinstance(xp, list) and xp and isinstance(xp[0], dict):
            collect_from(xp[0])

    return images


def _text_to_html_paragraphs(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    out = []
    for p in paras:
        escaped = html.escape(p)
        # Convert bare URLs into clickable links
        escaped = re.sub(
            r"(https?://[^\s<]+)",
            r'<a href="\1" target="_blank">\1</a>',
            escaped,
        )
        escaped = escaped.replace("\n", "<br />")
        out.append(f"<p>{escaped}</p>")
    return "\n".join(out)


def build_rss_from_arctic_shift_json(
    raw_json: bytes, self_url: str, feed_title: str, src_url: str
) -> tuple[bytes, int, int]:
    """Convert Arctic Shift posts JSON into rich RSS 2.0 XML with all OP & gallery images."""
    payload = json.loads(raw_json.decode("utf-8"))
    posts = payload.get("data") or []

    parsed_src = urllib.parse.urlparse(src_url)
    qs = urllib.parse.parse_qs(parsed_src.query)
    sub = (qs.get("subreddit") or [""])[0]
    channel_link = f"https://www.reddit.com/r/{sub}/" if sub else "https://www.reddit.com/"

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = feed_title
    ET.SubElement(channel, "link").text = channel_link
    ET.SubElement(channel, "description").text = feed_title
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        {"href": self_url, "rel": "self", "type": "application/rss+xml"},
    )

    item_count = 0
    image_count = 0

    for post in posts:
        if not isinstance(post, dict):
            continue
        # Skip AutoMod / Reddit-removed empty posts
        if post.get("removed_by_category") and (post.get("selftext") or "").strip() in ("", "[removed]"):
            continue

        permalink = post.get("permalink") or ""
        post_link = (
            f"https://www.reddit.com{permalink}"
            if permalink.startswith("/")
            else (post.get("url") or channel_link)
        )
        title = html.unescape((post.get("title") or "(Untitled)").strip())
        author = (post.get("author") or "").strip()
        created_utc = post.get("created_utc") or post.get("created") or 0
        pub_dt = dt.datetime.fromtimestamp(int(created_utc), tz=dt.timezone.utc) if created_utc else dt.datetime.now(dt.timezone.utc)
        pub_str = pub_dt.strftime("%a, %d %b %Y %H:%M:%S GMT")

        images = _extract_reddit_post_images(post)
        selftext = (post.get("selftext") or "").strip()
        if not selftext:
            xp = post.get("crosspost_parent_list") or []
            if isinstance(xp, list) and xp and isinstance(xp[0], dict):
                selftext = (xp[0].get("selftext") or "").strip()

        parts: list[str] = []
        for img in images:
            parts.append(f'<p><img src="{html.escape(img, quote=True)}" alt="" /></p>')
        if selftext and selftext != "[removed]":
            parts.append(_text_to_html_paragraphs(selftext))

        ext_url = (post.get("url_overridden_by_dest") or post.get("url") or "").strip()
        if ext_url and ext_url != post_link and ext_url not in images and not ext_url.startswith("https://www.reddit.com/gallery/"):
            parts.append(f'<p><a href="{html.escape(ext_url, quote=True)}">{html.escape(ext_url)}</a></p>')

        flair = (post.get("link_flair_text") or "").strip()
        meta_bits = []
        if author:
            meta_bits.append(f"u/{html.escape(author)}")
        if flair:
            meta_bits.append(f"[{html.escape(flair)}]")
        meta_bits.append(f'<a href="{html.escape(post_link, quote=True)}">View comments on Reddit</a>')
        parts.append(f'<p><small>{" &bull; ".join(meta_bits)}</small></p>')

        item = ET.SubElement(channel, "item")
        guid = ET.SubElement(item, "guid", {"isPermaLink": "true"})
        guid.text = post_link
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "link").text = post_link
        ET.SubElement(item, "description").text = "\n".join(parts)
        if author:
            ET.SubElement(item, f"{{{DC_NS}}}creator").text = f"u/{author}"
        ET.SubElement(item, "pubDate").text = pub_str
        if post.get("subreddit"):
            ET.SubElement(item, "category").text = str(post["subreddit"])

        if images:
            image_count += 1
            lead = images[0]
            ET.SubElement(
                item,
                "enclosure",
                {"url": lead, "type": _guess_image_mime(lead), "length": "0"},
            )
            ET.SubElement(
                item,
                f"{{{MEDIA_NS}}}content",
                {"url": lead, "medium": "image"},
            )
        item_count += 1

    xml_out = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_out, item_count, image_count


def _extract_telegram_handle(url: str) -> str:
    """Return the public Telegram channel handle from t.me/<handle> or t.me/s/<handle>, or ''."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    if host not in ("t.me", "telegram.me", "telegram.dog"):
        return ""
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if not parts:
        return ""
    if parts[0].lower() == "s" and len(parts) >= 2:
        handle = parts[1]
    else:
        handle = parts[0]
    if handle.startswith("+") or handle.lower() in ("joinchat", "addstickers", "share", "proxy", "socks"):
        return ""
    return handle if re.fullmatch(r"[A-Za-z0-9_]{3,64}", handle) else ""


def _is_telegram_channel_url(url: str) -> bool:
    return bool(_extract_telegram_handle(url))


def _to_telegram_preview_url(url: str) -> str:
    handle = _extract_telegram_handle(url)
    return f"https://t.me/s/{handle}" if handle else url


def _clean_telegram_html(snippet: str) -> str:
    """Normalize Telegram widget HTML into clean RSS-friendly HTML."""
    if not snippet:
        return ""
    # Replace Telegram emoji wrappers <i class="emoji" ...><b>😅</b></i> with raw emoji text
    cleaned = re.sub(
        r'<i\b[^>]*class=["\'][^"\']*\bemoji\b[^"\']*["\'][^>]*>(.*?)</i>',
        lambda m: re.sub(r"</?b>", "", m.group(1)),
        snippet,
        flags=re.IGNORECASE | re.DOTALL,
    )
    # Remove inline onclick confirm handlers
    cleaned = re.sub(r'\s+onclick="[^"]*"', "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+onclick='[^']*'", "", cleaned, flags=re.IGNORECASE)
    # Fix protocol-relative URLs
    cleaned = cleaned.replace('href="//', 'href="https://').replace('src="//', 'src="https://')
    return cleaned.strip()


def _extract_balanced_div_inner(block: str, open_tag_pattern: str) -> str:
    """Extract inner HTML of the first <div> matching open_tag_pattern, handling nested <div>s."""
    m = re.search(open_tag_pattern, block, re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    pos = m.end()
    depth = 1
    for tok in re.finditer(r"<(/?)div\b[^>]*>", block[pos:], re.IGNORECASE):
        if tok.group(1) == "/":
            depth -= 1
            if depth == 0:
                return block[pos : pos + tok.start()]
        else:
            depth += 1
    return ""


def _html_to_plain_text(snippet: str) -> str:
    if not snippet:
        return ""
    txt = re.sub(r"<br\s*/?>", "\n", snippet, flags=re.IGNORECASE)
    txt = re.sub(r"</p>", "\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def parse_telegram_channel_html(raw_html: str, handle: str) -> tuple[str, list[dict]]:
    """Parse a public Telegram channel web preview (t.me/s/<handle>) into structured posts (newest first)."""
    ch_title = f"@{handle}"
    m_ch = re.search(
        r'<div[^>]*class=["\'][^"\']*tgme_channel_info_header_title[^"\']*["\'][^>]*>(.*?)</div>',
        raw_html,
        re.IGNORECASE | re.DOTALL,
    )
    if m_ch:
        parsed_title = _html_to_plain_text(m_ch.group(1)).strip()
        if parsed_title:
            ch_title = parsed_title

    blocks = re.split(r'(?=<div\s+class="tgme_widget_message_wrap\b)', raw_html)[1:]
    posts: list[dict] = []

    for block in reversed(blocks):
        m_post = re.search(r'data-post="([^"]+)"', block)
        if not m_post:
            continue
        post_id = m_post.group(1).strip()
        post_link = f"https://t.me/{post_id}"

        # Timestamp
        pub_dt = dt.datetime.now(dt.timezone.utc)
        m_time = re.search(r'<time[^>]+datetime="([^"]+)"', block)
        if m_time:
            try:
                pub_dt = dt.datetime.fromisoformat(m_time.group(1).replace("Z", "+00:00"))
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=dt.timezone.utc)
            except ValueError:
                pass

        # Main message body (specifically js-message_text, NOT js-message_reply_text)
        raw_text_html = _extract_balanced_div_inner(
            block,
            r'<div[^>]*class="[^"]*\btgme_widget_message_text\b[^"]*\bjs-message_text\b[^"]*"[^>]*>',
        )
        body_html = _clean_telegram_html(raw_text_html)
        plain_text = _html_to_plain_text(body_html)

        # Attached documents (e.g. APK / ZIP files in beta & CI channels)
        docs: list[tuple[str, str]] = []
        for m_doc in re.finditer(
            r'<div[^>]*class="[^"]*tgme_widget_message_document_title[^"]*"[^>]*>(.*?)</div>'
            r'(?:\s*<div[^>]*class="[^"]*tgme_widget_message_document_extra[^"]*"[^>]*>(.*?)</div>)?',
            block,
            re.IGNORECASE | re.DOTALL,
        ):
            dname = _html_to_plain_text(m_doc.group(1))
            dextra = _html_to_plain_text(m_doc.group(2) or "")
            if dname:
                docs.append((dname, dextra))

        # Photos, video thumbnails, and link preview images (exclude user avatar & reply thumb)
        images: list[str] = []
        seen_imgs: set[str] = set()
        for pat in (
            r'class="[^"]*\btgme_widget_message_photo_wrap\b[^"]*"[^>]*style="[^"]*background-image:url\(\'([^\']+)\'\)',
            r'class="[^"]*\btgme_widget_message_video_thumb\b[^"]*"[^>]*style="[^"]*background-image:url\(\'([^\']+)\'\)',
            r'class="[^"]*\blink_preview_image\b[^"]*"[^>]*style="[^"]*background-image:url\(\'([^\']+)\'\)',
        ):
            for m_img in re.finditer(pat, block, re.IGNORECASE):
                img_u = html.unescape(m_img.group(1)).strip()
                if img_u.startswith("//"):
                    img_u = "https:" + img_u
                if img_u.startswith(("http://", "https://")) and img_u not in seen_imgs:
                    seen_imgs.add(img_u)
                    images.append(img_u)

        # Skip empty service notices (e.g. "Channel photo updated")
        if not plain_text and not docs and not images:
            continue

        # Build concise RSS item title
        if plain_text:
            first_line = plain_text.splitlines()[0].strip()
            item_title = first_line[:110].rstrip() + ("…" if len(first_line) > 110 else "")
        elif docs:
            item_title = docs[0][0]
        else:
            item_title = f"{ch_title} — Post #{post_id.split('/')[-1]}"

        posts.append(
            {
                "id": post_id,
                "link": post_link,
                "title": item_title,
                "pub_dt": pub_dt,
                "body_html": body_html,
                "plain_text": plain_text,
                "docs": docs,
                "images": images,
            }
        )

    return ch_title, posts


def build_rss_from_telegram_html(
    raw_html_bytes: bytes, self_url: str, feed_title: str, src_url: str
) -> tuple[bytes, int, int]:
    """Convert a public Telegram channel web preview (t.me/s/<handle>) into rich RSS 2.0 XML."""
    handle = _extract_telegram_handle(src_url)
    html_text = raw_html_bytes.decode("utf-8", errors="ignore")
    ch_title, posts = parse_telegram_channel_html(html_text, handle)
    if not posts:
        raise ValueError(f"No public Telegram posts found for @{handle} (group chat or private channel?)")

    channel_link = f"https://t.me/s/{handle}"
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = feed_title or ch_title
    ET.SubElement(channel, "link").text = channel_link
    ET.SubElement(channel, "description").text = f"Telegram public channel @{handle} ({ch_title})"
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        {"href": self_url, "rel": "self", "type": "application/rss+xml"},
    )

    image_count = 0
    for post in posts:
        parts: list[str] = []
        for img in post["images"]:
            parts.append(f'<p><img src="{html.escape(img, quote=True)}" alt="" /></p>')
        if post["body_html"]:
            parts.append(f'<div>{post["body_html"]}</div>')
        if post["docs"]:
            doc_items = "".join(
                f"<li><strong>{html.escape(name)}</strong>"
                + (f" ({html.escape(extra)})" if extra else "")
                + "</li>"
                for name, extra in post["docs"]
            )
            parts.append(f"<p><strong>Attachments:</strong></p><ul>{doc_items}</ul>")
        parts.append(
            f'<p><small>Telegram @{html.escape(handle)} &bull; '
            f'<a href="{html.escape(post["link"], quote=True)}">Open in Telegram</a></small></p>'
        )

        item = ET.SubElement(channel, "item")
        guid = ET.SubElement(item, "guid", {"isPermaLink": "true"})
        guid.text = post["link"]
        ET.SubElement(item, "title").text = post["title"]
        ET.SubElement(item, "link").text = post["link"]
        ET.SubElement(item, "description").text = "\n".join(parts)
        ET.SubElement(item, f"{{{DC_NS}}}creator").text = ch_title
        ET.SubElement(item, "pubDate").text = post["pub_dt"].strftime("%a, %d %b %Y %H:%M:%S GMT")

        if post["images"]:
            image_count += 1
            lead = post["images"][0]
            ET.SubElement(
                item,
                "enclosure",
                {"url": lead, "type": _guess_image_mime(lead), "length": "0"},
            )
            ET.SubElement(
                item,
                f"{{{MEDIA_NS}}}content",
                {"url": lead, "medium": "image"},
            )

    xml_out = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_out, len(posts), image_count


def _extract_meta_image(html_text: str, page_url: str) -> str:
    """Extract og:image, twitter:image, or itemprop=image from an article HTML <head>."""
    # Scan only the first 80KB (more than enough for <head>)
    head = html_text[:80_000]
    patterns = [
        r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']',
        r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image(?::src)?["\']',
        r'<meta[^>]+itemprop=["\']image["\'][^>]+content=["\']([^"\']+)["\']',
    ]
    for pat in patterns:
        m = re.search(pat, head, re.IGNORECASE)
        if m:
            raw_url = html.unescape(m.group(1)).strip()
            if raw_url and not raw_url.startswith("data:"):
                return urllib.parse.urljoin(page_url, raw_url)
    return ""


def fetch_og_image(article_url: str) -> str:
    code, body = _fetch_once(article_url, timeout=10, accept=HTML_ACCEPT, max_bytes=120_000)
    if code != 200 or not body:
        return ""
    text = body.decode("utf-8", errors="ignore")
    return _extract_meta_image(text, article_url)


def _guess_image_mime(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    mime, _ = mimetypes.guess_type(path)
    if mime and mime.startswith("image/"):
        return mime
    return "image/jpeg"


def load_cached_item_images(self_url: str) -> dict[str, str]:
    """Read previously published XML to reuse already-discovered og:image URLs without re-scraping."""
    cached: dict[str, str] = {}
    code, body = _fetch_once(self_url, timeout=12)
    if code != 200 or not body:
        return cached
    try:
        root = ET.fromstring(body)
        channel = root.find("channel")
        if channel is None:
            return cached
        for item in channel.findall("item"):
            link = (item.findtext("link") or "").strip()
            if not link:
                continue
            enc = item.find("enclosure")
            if enc is not None and enc.attrib.get("url"):
                cached[link] = enc.attrib["url"]
                continue
            mc = item.find(f"{{{MEDIA_NS}}}content")
            if mc is not None and mc.attrib.get("url"):
                cached[link] = mc.attrib["url"]
    except Exception:
        pass
    return cached


def _prepend_img_to_html(existing: str, img_url: str) -> str:
    img_tag = f'<p><img src="{html.escape(img_url, quote=True)}" alt="" /></p>'
    existing = (existing or "").strip()
    if "<img" in existing.lower():
        return existing
    if not existing:
        return img_tag
    if re.search(r"<(p|div|figure|h[1-6]|ul|ol|blockquote)\b", existing, re.IGNORECASE):
        return f"{img_tag}\n{existing}"
    return f"{img_tag}\n<p>{html.escape(existing)}</p>"


def enhance_rss(
    raw_xml: bytes,
    self_url: str,
    feed_title: str,
    cached_images: dict[str, str] | None = None,
    enable_og_fallback: bool = True,
) -> tuple[bytes, int, int]:
    root = ET.fromstring(raw_xml)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS feed is missing <channel>")

    title_el = channel.find("title")
    if title_el is not None:
        title_el.text = feed_title

    atom_self = None
    for link in channel.findall(f"{{{ATOM_NS}}}link"):
        if link.attrib.get("rel") == "self":
            atom_self = link
            break
    if atom_self is not None:
        atom_self.set("href", self_url)
    else:
        ET.SubElement(
            channel,
            f"{{{ATOM_NS}}}link",
            {"href": self_url, "rel": "self", "type": "application/rss+xml"},
        )

    items = channel.findall("item")
    cached_images = cached_images or {}
    generator = (channel.findtext("generator") or "").lower()
    is_townnews = "tncms" in generator

    # Pass 1: find images already in XML or cached from previous run
    item_images: list[str] = []
    missing_indices: list[tuple[int, str]] = []

    for idx, item in enumerate(items):
        img_url = ""
        enc = item.find("enclosure")
        if enc is not None:
            enc_type = (enc.attrib.get("type") or "").lower()
            enc_url = (enc.attrib.get("url") or "").strip()
            if enc_url and (enc_type.startswith("image/") or not enc_type):
                img_url = enc_url

        if not img_url:
            mc = item.find(f"{{{MEDIA_NS}}}content")
            if mc is not None and mc.attrib.get("url"):
                img_url = mc.attrib["url"].strip()

        if not img_url:
            mt = item.find(f"{{{MEDIA_NS}}}thumbnail")
            if mt is not None and mt.attrib.get("url"):
                img_url = mt.attrib["url"].strip()

        if not img_url:
            content_el = item.find(f"{{{CONTENT_NS}}}encoded")
            if content_el is not None and content_el.text:
                img_url = _extract_img_from_html_snippet(content_el.text)

        if not img_url:
            desc_el = item.find("description")
            if desc_el is not None and desc_el.text:
                img_url = _extract_img_from_html_snippet(desc_el.text)

        link = (item.findtext("link") or "").strip()
        if not img_url and link and link in cached_images:
            img_url = cached_images[link]

        item_images.append(img_url)
        if not img_url and link.startswith(("http://", "https://")):
            missing_indices.append((idx, link))

    # Pass 2: for non-TownNews/non-Reddit/non-GoogleNews feeds (WordPress, blogs, etc.), fetch og:image
    skip_og_hosts = ("reddit.com", "news.google.com")
    if enable_og_fallback and missing_indices and not is_townnews:
        to_fetch = [
            (i, u)
            for i, u in missing_indices
            if not any(h in urllib.parse.urlparse(u).netloc.lower() for h in skip_og_hosts)
        ][:25]
        if to_fetch:
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
                future_map = {ex.submit(fetch_og_image, url): idx for idx, url in to_fetch}
                for fut in concurrent.futures.as_completed(future_map):
                    idx = future_map[fut]
                    try:
                        found = fut.result()
                        if found:
                            item_images[idx] = found
                    except Exception:
                        pass

    # Pass 3: attach enclosure + media:content + <img> in description AND content:encoded
    image_count = 0
    for idx, item in enumerate(items):
        img_url = item_images[idx]
        if not img_url:
            continue
        image_count += 1

        if item.find("enclosure") is None:
            ET.SubElement(
                item,
                "enclosure",
                {"url": img_url, "type": _guess_image_mime(img_url), "length": "0"},
            )

        if item.find(f"{{{MEDIA_NS}}}content") is None:
            ET.SubElement(
                item,
                f"{{{MEDIA_NS}}}content",
                {"url": img_url, "medium": "image"},
            )

        desc = item.find("description")
        if desc is None:
            desc = ET.SubElement(item, "description")
        desc.text = _prepend_img_to_html(desc.text or "", img_url)

        content_el = item.find(f"{{{CONTENT_NS}}}encoded")
        if content_el is not None:
            content_el.text = _prepend_img_to_html(content_el.text or "", img_url)

    xml_out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_out, len(items), image_count


def fetch_one(
    feed: dict,
    base_url: str,
    out_dir: pathlib.Path,
    jitter: bool = False,
    use_homelab_cache: bool = True,
) -> tuple[dict, bool]:
    filename = feed["file"]
    title = feed["title"]
    src_url = feed["url"]
    self_url = f"{base_url}/{filename}"
    out_path = out_dir / filename

    if jitter:
        max_wait = 18.0 if _is_arctic_shift_posts_url(src_url) else 8.0
        time.sleep(random.uniform(0.5, max_wait))

    cached_images = {} if (_is_arctic_shift_posts_url(src_url) or _is_telegram_channel_url(src_url)) else load_cached_item_images(self_url)

    try:
        status_note = ""
        if _is_telegram_channel_url(src_url):
            raw = fetch_bytes(_to_telegram_preview_url(src_url), retries=2, accept=HTML_ACCEPT)
            enhanced, items, images = build_rss_from_telegram_html(raw, self_url, title, src_url)
        elif _is_arctic_shift_posts_url(src_url):
            # Tier 1: Arctic Shift JSON (full post text + OP/gallery/crosspost images)
            raw = None
            last_exc: Exception | None = None
            for days in (7, 2, 1):
                try:
                    raw = fetch_bytes(_to_arctic_shift_json_url(src_url, days=days), retries=1)
                    payload = json.loads(raw.decode("utf-8"))
                    if not isinstance(payload.get("data"), list):
                        raise ValueError(f"Arctic Shift returned invalid payload: {payload.get('error')}")
                    break
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    raw = None
                    # Only narrow date window on HTTP 422 timeout; fail fast on 5xx outage
                    if exc.code != 422:
                        break
                except Exception as exc:
                    last_exc = exc
                    raw = None
                    break

            if raw is not None:
                # For quiet subreddits with < 5 posts in 7 days, widen to 45 days if possible
                try:
                    cnt = len((json.loads(raw.decode("utf-8")).get("data") or []))
                    if cnt < 5:
                        wider = fetch_bytes(_to_arctic_shift_json_url(src_url, days=45), retries=1)
                        if len((json.loads(wider.decode("utf-8")).get("data") or [])) > cnt:
                            raw = wider
                except Exception:
                    pass
                enhanced, items, images = build_rss_from_arctic_shift_json(raw, self_url, title, src_url)
            else:
                # Tier 2: Pre-enriched cache from non-datacenter fetcher (includes OP/gallery images)
                cache_hit = fetch_reddit_from_homelab_cache(filename) if use_homelab_cache else None
                if cache_hit is not None:
                    enhanced, items, images = cache_hit
                    status_note = " via homelab cache"
                else:
                    # Tier 3: Automatic Google News RSS failover (newest-first) while Arctic Shift is offline
                    sub = _extract_arctic_shift_subreddit(src_url)
                    if not sub:
                        assert last_exc is not None
                        raise last_exc
                    print(
                        f"[INFO] {filename}: Arctic Shift unavailable ({last_exc}); using Google News RSS fallback for r/{sub}",
                        file=sys.stderr,
                    )
                    enhanced, items, images = fetch_reddit_via_google_news(
                        sub, self_url, title, local_cache_path=out_path
                    )
                    status_note = " via Google News + Reddit Embed" if images > 0 else " via Google News fallback"
        else:
            fetch_url = _refresh_arctic_shift_after(src_url)
            raw = fetch_bytes(fetch_url)
            enhanced, items, images = enhance_rss(raw, self_url, title, cached_images=cached_images)
        out_path.write_bytes(enhanced)
        msg = f"OK{status_note} ({items} items, {images} with images)"
        print(f"[OK] {filename}: {msg}")
        return {"file": filename, "title": title, "status": msg}, True
    except Exception as exc:
        print(f"[WARN] {filename} fetch failed: {exc}", file=sys.stderr)
        try:
            cached = fetch_bytes(self_url, timeout=15, retries=1)
            ET.fromstring(cached)
            out_path.write_bytes(cached)
            msg = f"Kept cached copy (upstream error: {type(exc).__name__})"
            print(f"[FALLBACK] {filename}: {msg}")
            return {"file": filename, "title": title, "status": msg}, True
        except Exception as fallback_exc:
            msg = f"Failed ({type(exc).__name__})"
            print(f"[ERR] {filename} fallback also unavailable: {fallback_exc}", file=sys.stderr)
            return {"file": filename, "title": title, "status": msg}, False


def build_index(base_url: str, statuses: list[dict], updated_iso: str) -> str:
    rows = []
    for s in statuses:
        feed_url = f"{base_url}/{s['file']}"
        rows.append(
            f"<tr>"
            f"<td>{html.escape(s['title'])}</td>"
            f"<td><a href=\"{html.escape(s['file'])}\">{html.escape(feed_url)}</a></td>"
            f"<td>{html.escape(s['status'])}</td>"
            f"</tr>"
        )
    rows_html = "\n      ".join(rows)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Local RSS Feeds</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 960px; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
    th, td {{ border: 1px solid #ddd; padding: 0.6rem 0.75rem; text-align: left; }}
    th {{ background: #f5f5f5; }}
    code {{ background: #f2f2f2; padding: 0.1rem 0.3rem; border-radius: 3px; }}
  </style>
</head>
<body>
  <h1>Local RSS Feeds</h1>
  <p>Last updated: <code>{html.escape(updated_iso)}</code></p>
  <table>
    <thead>
      <tr><th>Feed</th><th>URL for Inoreader</th><th>Status</th></tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="Fetch only the feed matching this output filename")
    parser.add_argument("--reddit-only", action="store_true", help="Fetch only Reddit feeds (for non-datacenter enricher)")
    parser.add_argument("--no-homelab-cache", action="store_true", help="Bypass reading the homelab-cache GitHub Release")
    parser.add_argument("--upload-release", help="Pack reddit-*.xml and upload to <owner/repo> homelab-cache release")
    parser.add_argument("--build-index", action="store_true", help="Build index.html from existing status JSON files")
    parser.add_argument("--out-dir", default=str(OUT_DIR), help="Output directory")
    parser.add_argument("--jitter", action="store_true", help="Add small random startup delay to smooth bursts")
    args = parser.parse_args()

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    base_url = cfg["site_base_url"].rstrip("/")
    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.build_index:
        (out_dir / ".nojekyll").write_text("", encoding="utf-8")
        statuses: list[dict] = []
        any_xml = False
        for feed in cfg["feeds"]:
            filename = feed["file"]
            status_file = out_dir / f"{filename}.status.json"
            if (out_dir / filename).exists():
                any_xml = True
            if status_file.exists():
                statuses.append(json.loads(status_file.read_text(encoding="utf-8")))
                status_file.unlink()
            else:
                statuses.append({"file": filename, "title": feed["title"], "status": "Missing"})
        updated_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        (out_dir / "index.html").write_text(build_index(base_url, statuses, updated_iso), encoding="utf-8")
        return 0 if any_xml else 1

    feeds = cfg["feeds"]
    if args.only:
        feeds = [f for f in feeds if f["file"] == args.only]
        if not feeds:
            print(f"Unknown feed: {args.only}", file=sys.stderr)
            return 1
    elif args.reddit_only:
        feeds = [f for f in feeds if _is_arctic_shift_posts_url(f["url"])]

    use_cache = not args.no_homelab_cache
    any_succeeded = False
    statuses = []
    if args.reddit_only:
        random.shuffle(feeds)
        for idx, fd in enumerate(feeds):
            status, ok = fetch_one(fd, base_url, out_dir, jitter=False, use_homelab_cache=use_cache)
            statuses.append(status)
            if ok:
                any_succeeded = True
        if args.upload_release and any_succeeded:
            upload_homelab_cache_tarball(out_dir, args.upload_release)
        return 0 if any_succeeded else 1

    for idx, feed in enumerate(feeds):
        if idx > 0:
            time.sleep(5)
        status, ok = fetch_one(feed, base_url, out_dir, jitter=args.jitter, use_homelab_cache=use_cache)
        statuses.append(status)
        if args.only:
            (out_dir / f"{feed['file']}.status.json").write_text(json.dumps(status), encoding="utf-8")
        if ok:
            any_succeeded = True

    if not args.only:
        (out_dir / ".nojekyll").write_text("", encoding="utf-8")
        updated_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        (out_dir / "index.html").write_text(build_index(base_url, statuses, updated_iso), encoding="utf-8")

    return 0 if any_succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
