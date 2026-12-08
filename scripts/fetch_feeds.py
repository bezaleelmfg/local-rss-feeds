#!/usr/bin/env python3
"""Fetch US-regional RSS feeds and publish them with embedded article images for Inoreader."""

from __future__ import annotations

import datetime as dt
import html
import json
import pathlib
import sys
import time
import urllib.error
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


def fetch_bytes(url: str, timeout: int = 25, retries: int = 3) -> bytes:
    last_exc: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    wait = int(retry_after) if retry_after else 15 * (attempt + 1)
                except ValueError:
                    wait = 15 * (attempt + 1)
                wait = max(5, min(wait, 60))
                print(f"  HTTP {exc.code} for {url}; retrying in {wait}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
        except Exception as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(10)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def enhance_rss(raw_xml: bytes, self_url: str, feed_title: str) -> tuple[bytes, int, int]:
    root = ET.fromstring(raw_xml)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS feed is missing <channel>")

    # Set clean feed title
    title_el = channel.find("title")
    if title_el is not None:
        title_el.text = feed_title

    # Update or insert atom:link rel="self"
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

    item_count = 0
    image_count = 0

    for item in channel.findall("item"):
        item_count += 1
        img_url = None

        enclosure = item.find("enclosure")
        if enclosure is not None:
            enc_type = (enclosure.attrib.get("type") or "").lower()
            enc_url = enclosure.attrib.get("url")
            if enc_url and (enc_type.startswith("image/") or not enc_type):
                img_url = enc_url

        if not img_url:
            media_content = item.find(f"{{{MEDIA_NS}}}content")
            if media_content is not None and media_content.attrib.get("url"):
                img_url = media_content.attrib["url"]

        if not img_url:
            media_thumb = item.find(f"{{{MEDIA_NS}}}thumbnail")
            if media_thumb is not None and media_thumb.attrib.get("url"):
                img_url = media_thumb.attrib["url"]

        if img_url:
            image_count += 1
            # Ensure media:content exists alongside enclosure
            if item.find(f"{{{MEDIA_NS}}}content") is None:
                ET.SubElement(
                    item,
                    f"{{{MEDIA_NS}}}content",
                    {"url": img_url, "medium": "image"},
                )

            # Embed <img> at the top of <description> so Inoreader renders thumbnails in all views
            desc = item.find("description")
            if desc is None:
                desc = ET.SubElement(item, "description")
            existing = (desc.text or "").strip()
            if "<img" not in existing.lower():
                img_tag = f'<p><img src="{html.escape(img_url, quote=True)}" alt="" /></p>'
                if existing:
                    body_html = existing if "<p" in existing.lower() else f"<p>{html.escape(existing)}</p>"
                    desc.text = f"{img_tag}\n{body_html}"
                else:
                    desc.text = img_tag

    xml_out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_out, item_count, image_count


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
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    base_url = cfg["site_base_url"].rstrip("/")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")

    statuses: list[dict] = []
    any_succeeded = False

    for idx, feed in enumerate(cfg["feeds"]):
        if idx > 0:
            time.sleep(6)
        filename = feed["file"]
        title = feed["title"]
        src_url = feed["url"]
        self_url = f"{base_url}/{filename}"
        out_path = OUT_DIR / filename

        try:
            raw = fetch_bytes(src_url)
            enhanced, items, images = enhance_rss(raw, self_url, title)
            out_path.write_bytes(enhanced)
            any_succeeded = True
            msg = f"OK ({items} items, {images} with images)"
            print(f"[OK] {filename}: {msg}")
            statuses.append({"file": filename, "title": title, "status": msg})
        except Exception as exc:
            print(f"[WARN] {filename} fetch failed: {exc}", file=sys.stderr)
            # Fall back to previously published feed so transient errors don't erase it
            try:
                cached = fetch_bytes(self_url, timeout=15)
                ET.fromstring(cached)
                out_path.write_bytes(cached)
                msg = f"Kept cached copy (upstream error: {type(exc).__name__})"
                print(f"[FALLBACK] {filename}: {msg}")
                statuses.append({"file": filename, "title": title, "status": msg})
            except Exception as fallback_exc:
                msg = f"Failed ({type(exc).__name__})"
                print(f"[ERR] {filename} fallback also unavailable: {fallback_exc}", file=sys.stderr)
                statuses.append({"file": filename, "title": title, "status": msg})

    updated_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    (OUT_DIR / "index.html").write_text(build_index(base_url, statuses, updated_iso), encoding="utf-8")

    return 0 if any_succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
