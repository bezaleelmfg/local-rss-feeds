#!/usr/bin/env python3
"""Local desktop app server + Edge App Mode launcher for RSS Feed Studio."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import mimetypes
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# Allow running directly as `python app/server.py`
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.discovery import build_opml, bulk_convert, discover_feeds, inoreader_subscribe_url
from app.mirror import (
    add_mirror_feed,
    get_mirror_state,
    get_recent_runs,
    push_and_deploy,
    remove_mirror_feed,
    test_local_fetch,
    trigger_workflow,
)

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"
ASSETS_DIR = pathlib.Path(__file__).resolve().parent / "assets"
APP_DATA_DIR = pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home()) / "RSSFeedStudio"
HISTORY_FILE = APP_DATA_DIR / "history.json"
EDGE_PROFILE_DIR = APP_DATA_DIR / "edge-profile"

_history_lock = threading.Lock()
_last_heartbeat = time.monotonic()
_client_seen = False
_shutdown_requested = threading.Event()


def load_history() -> list[dict[str, Any]]:
    with _history_lock:
        if not HISTORY_FILE.exists():
            return []
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save_history_entry(entry: dict[str, Any]) -> None:
    with _history_lock:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        items = []
        if HISTORY_FILE.exists():
            try:
                raw = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    items = raw
            except Exception:
                items = []
        # Deduplicate by input_url
        items = [it for it in items if it.get("input_url") != entry.get("input_url")]
        items.insert(0, entry)
        items = items[:100]
        HISTORY_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def delete_history_entry(input_url: str | None = None) -> list[dict[str, Any]]:
    with _history_lock:
        if not input_url:
            if HISTORY_FILE.exists():
                HISTORY_FILE.unlink()
            return []
        items = []
        if HISTORY_FILE.exists():
            try:
                items = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            except Exception:
                items = []
        items = [it for it in items if it.get("input_url") != input_url]
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")
        return items


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "RSSFeedStudio/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep stdout clean when running as desktop app
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _serve_file(self, path: pathlib.Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ctype, _ = mimetypes.guess_type(str(path))
        if path.suffix == ".svg":
            ctype = "image/svg+xml"
        elif path.suffix == ".ico":
            ctype = "image/x-icon"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        global _last_heartbeat, _client_seen
        parsed = urllib.parse.urlparse(self.path)
        p = parsed.path

        if p == "/api/health":
            self._send_json({"ok": True, "app": "RSS Feed Studio"})
            return
        if p == "/api/history":
            self._send_json({"ok": True, "items": load_history()})
            return
        if p == "/api/mirror":
            self._send_json(get_mirror_state())
            return
        if p == "/api/mirror/runs":
            self._send_json(get_recent_runs())
            return
        if p == "/favicon.ico":
            ico = ASSETS_DIR / "icon.ico"
            if ico.exists():
                self._serve_file(ico)
            else:
                self._serve_file(ASSETS_DIR / "icon.svg")
            return
        if p.startswith("/assets/"):
            rel = p.removeprefix("/assets/")
            target = (ASSETS_DIR / rel).resolve()
            if str(target).startswith(str(ASSETS_DIR.resolve())):
                self._serve_file(target)
                return
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        if p == "/" or p == "/index.html":
            _client_seen = True
            _last_heartbeat = time.monotonic()
            self._serve_file(STATIC_DIR / "index.html")
            return

        rel = p.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if str(target).startswith(str(STATIC_DIR.resolve())) and target.is_file():
            self._serve_file(target)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        global _last_heartbeat, _client_seen
        p = urllib.parse.urlparse(self.path).path
        body = self._read_json()

        if p == "/api/heartbeat":
            _client_seen = True
            _last_heartbeat = time.monotonic()
            self._send_json({"ok": True})
            return

        if p == "/api/shutdown":
            self._send_json({"ok": True})
            _shutdown_requested.set()
            return

        if p == "/api/discover":
            url = (body.get("url") or "").strip()
            options = body.get("options") or {}
            result = discover_feeds(url, options)
            if result.get("ok") and result.get("candidates"):
                cands = result["candidates"]
                best = next((c for c in cands if c.get("recommended")), cands[0])
                save_history_entry(
                    {
                        "input_url": result["meta"]["input_url"],
                        "platform": result["meta"].get("detected_platform", "Website"),
                        "best_title": best.get("title", ""),
                        "best_url": best.get("url", ""),
                        "inoreader_url": best.get("inoreader_url") or inoreader_subscribe_url(best.get("url", "")),
                        "verified": bool(best.get("verified")),
                        "image_count": int(best.get("image_count") or 0),
                        "needs_mirror": bool(best.get("needs_mirror")),
                        "saved_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                    }
                )
            self._send_json(result)
            return

        if p == "/api/bulk":
            raw = body.get("text") or ""
            items = bulk_convert(
                raw,
                reddit_mode=body.get("reddit_mode") or "arctic-shift",
                after_date=body.get("reddit_after") or "2026-11-01",
                limit=int(body.get("reddit_limit") or 25),
                google_when=body.get("google_when") or "7d",
            )
            self._send_json({"ok": True, "items": items})
            return

        if p == "/api/opml":
            items = body.get("items") or []
            folder = body.get("folder") or "RSS Feed Studio"
            opml_xml = build_opml(items, folder_name=folder)
            payload = opml_xml.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="inoreader-feeds.opml"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if p == "/api/history/delete":
            items = delete_history_entry(body.get("input_url"))
            self._send_json({"ok": True, "items": items})
            return

        if p == "/api/mirror/add":
            res = add_mirror_feed(
                filename=body.get("file") or "",
                title=body.get("title") or "",
                url=body.get("url") or "",
            )
            self._send_json(res)
            return

        if p == "/api/mirror/remove":
            res = remove_mirror_feed(body.get("file") or "")
            self._send_json(res)
            return

        if p == "/api/mirror/deploy":
            res = push_and_deploy(body.get("message") or "Update feeds.json via RSS Feed Studio")
            self._send_json(res)
            return

        if p == "/api/mirror/trigger":
            self._send_json(trigger_workflow())
            return

        if p == "/api/mirror/test":
            self._send_json(test_local_fetch(body.get("file") or ""))
            return

        if p == "/api/open-url":
            target = (body.get("url") or "").strip()
            if target.startswith(("http://", "https://")):
                webbrowser.open(target)
                self._send_json({"ok": True})
            else:
                self._send_json({"ok": False, "error": "Invalid URL"}, status=400)
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def find_edge_or_chrome() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if pathlib.Path(path).exists():
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def launch_app_window(url: str) -> subprocess.Popen | None:
    browser = find_edge_or_chrome()
    if browser:
        EDGE_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser,
            f"--app={url}",
            f"--user-data-dir={EDGE_PROFILE_DIR}",
            "--window-size=1260,840",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        return subprocess.Popen(cmd)
    webbrowser.open(url)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="RSS Feed Studio desktop app")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 = auto)")
    parser.add_argument("--no-browser", action="store_true", help="Run server without opening a window")
    parser.add_argument("--no-auto-exit", action="store_true", help="Do not exit when window closes")
    args = parser.parse_args()

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), StudioHandler)
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"RSS Feed Studio listening on {url}", flush=True)

    proc: subprocess.Popen | None = None
    if not args.no_browser:
        proc = launch_app_window(url)

    def watchdog() -> None:
        global _last_heartbeat
        while not _shutdown_requested.is_set():
            time.sleep(1.5)
            if args.no_auto_exit:
                continue
            if proc is not None and proc.poll() is not None and _client_seen:
                if time.monotonic() - _last_heartbeat > 4.0:
                    _shutdown_requested.set()
                    break
            if _client_seen and (time.monotonic() - _last_heartbeat > 12.0):
                _shutdown_requested.set()
                break
        httpd.shutdown()

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
