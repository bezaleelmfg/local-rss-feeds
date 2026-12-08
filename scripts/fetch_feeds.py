#!/usr/bin/env python3
"""Fetch RSS feeds and publish them with embedded article images (including og:image fallback) for Inoreader."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import mimetypes
import pathlib
import random
import re
import shutil
import subprocess
import sys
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


def fetch_bytes(url: str, timeout: int = 25, retries: int = 3) -> bytes:
    last_code = 0
    for attempt in range(retries):
        code, body = _fetch_once(url, timeout=timeout)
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


def _refresh_arctic_shift_after(url: str) -> str:
    """Keep Arctic Shift `after=YYYY-MM-DD` within the last 7 days so busy subreddits don't 422 timeout."""
    parsed = urllib.parse.urlparse(url)
    if "arctic-shift.photon-reddit.com" not in parsed.netloc.lower():
        return url
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if "after" not in qs:
        return url
    fresh = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    qs["after"] = [fresh]
    new_query = urllib.parse.urlencode(qs, doseq=True)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))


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


def fetch_one(feed: dict, base_url: str, out_dir: pathlib.Path, jitter: bool = False) -> tuple[dict, bool]:
    filename = feed["file"]
    title = feed["title"]
    src_url = feed["url"]
    self_url = f"{base_url}/{filename}"
    out_path = out_dir / filename

    if jitter:
        time.sleep(random.uniform(0.5, 8.0))

    cached_images = load_cached_item_images(self_url)

    try:
        fetch_url = _refresh_arctic_shift_after(src_url)
        raw = fetch_bytes(fetch_url)
        enhanced, items, images = enhance_rss(raw, self_url, title, cached_images=cached_images)
        out_path.write_bytes(enhanced)
        msg = f"OK ({items} items, {images} with images)"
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

    any_succeeded = False
    statuses = []
    for idx, feed in enumerate(feeds):
        if idx > 0:
            time.sleep(5)
        status, ok = fetch_one(feed, base_url, out_dir, jitter=args.jitter)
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
