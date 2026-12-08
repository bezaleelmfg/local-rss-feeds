#!/usr/bin/env python3
"""Fetch US-regional RSS feeds and publish them with embedded article images for Inoreader."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import pathlib
import shutil
import subprocess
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


def _fetch_once(url: str, timeout: int = 25) -> tuple[int, bytes]:
    if shutil.which("curl"):
        cmd = [
            "curl",
            "-sS",
            "-L",
            "--max-time",
            str(timeout),
            "-A",
            HEADERS["User-Agent"],
            "-H",
            f"Accept: {HEADERS['Accept']}",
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
                return int(code_bytes.strip()), body
            except ValueError:
                pass
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def fetch_bytes(url: str, timeout: int = 25, retries: int = 3) -> bytes:
    last_code = 0
    for attempt in range(retries):
        code, body = _fetch_once(url, timeout=timeout)
        if code == 200 and body:
            return body
        last_code = code
        if code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
            wait = 20 * (attempt + 1)
            print(f"  HTTP {code} for {url}; retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)
            continue
        raise urllib.error.HTTPError(url, code, f"HTTP {code}", {}, None)
    raise urllib.error.HTTPError(url, last_code, f"HTTP {last_code}", {}, None)


def enhance_rss(raw_xml: bytes, self_url: str, feed_title: str) -> tuple[bytes, int, int]:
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
            if item.find(f"{{{MEDIA_NS}}}content") is None:
                ET.SubElement(
                    item,
                    f"{{{MEDIA_NS}}}content",
                    {"url": img_url, "medium": "image"},
                )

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


def fetch_one(feed: dict, base_url: str, out_dir: pathlib.Path) -> tuple[dict, bool]:
    filename = feed["file"]
    title = feed["title"]
    src_url = feed["url"]
    self_url = f"{base_url}/{filename}"
    out_path = out_dir / filename

    try:
        raw = fetch_bytes(src_url)
        enhanced, items, images = enhance_rss(raw, self_url, title)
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
        status, ok = fetch_one(feed, base_url, out_dir)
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
