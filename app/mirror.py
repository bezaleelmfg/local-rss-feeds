"""Manage feeds.json, live GitHub Pages status, git push, and GitHub Actions workflow triggers."""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Any

from .discovery import http_fetch, inoreader_subscribe_url, slugify_filename

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FEEDS_JSON = REPO_ROOT / "feeds.json"
FETCH_SCRIPT = REPO_ROOT / "scripts" / "fetch_feeds.py"
GH_REPO = "bezaleelmfg/local-rss-feeds"


def _run(cmd: list[str], timeout: int = 45) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def load_mirror_config() -> dict[str, Any]:
    if not FEEDS_JSON.exists():
        return {"site_base_url": "https://bezaleelmfg.github.io/local-rss-feeds", "feeds": []}
    return json.loads(FEEDS_JSON.read_text(encoding="utf-8"))


def save_mirror_config(cfg: dict[str, Any]) -> None:
    FEEDS_JSON.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def fetch_live_pages_status(base_url: str) -> tuple[str, dict[str, str]]:
    """Parse live status table from GitHub Pages index.html."""
    code, _, body, _ = http_fetch(base_url.rstrip("/") + "/", timeout=12)
    if code != 200 or not body:
        return "", {}
    text = body.decode("utf-8", errors="ignore")
    m_upd = re.search(r"Last updated:\s*<code>([^<]+)</code>", text)
    updated = m_upd.group(1).strip() if m_upd else ""
    statuses: dict[str, str] = {}
    for m in re.finditer(r'<tr><td>[^<]*</td><td><a href="([^"]+)">[^<]*</a></td><td>([^<]+)</td></tr>', text):
        statuses[m.group(1).strip()] = m.group(2).strip()
    return updated, statuses


def get_mirror_state() -> dict[str, Any]:
    cfg = load_mirror_config()
    base_url = cfg.get("site_base_url", "https://bezaleelmfg.github.io/local-rss-feeds").rstrip("/")
    updated, live_statuses = fetch_live_pages_status(base_url)

    feeds_out = []
    for f in cfg.get("feeds", []):
        filename = f["file"]
        pages_url = f"{base_url}/{filename}"
        feeds_out.append(
            {
                "file": filename,
                "title": f["title"],
                "url": f["url"],
                "pages_url": pages_url,
                "inoreader_url": inoreader_subscribe_url(pages_url),
                "live_status": live_statuses.get(filename, "Pending deploy"),
            }
        )

    # Check uncommitted changes to feeds.json
    rc, diff_out, _ = _run(["git", "-c", "safe.directory=*", "status", "--porcelain", "feeds.json"], timeout=10)
    dirty = bool(rc == 0 and diff_out)

    return {
        "ok": True,
        "site_base_url": base_url,
        "last_updated": updated,
        "dirty": dirty,
        "feeds": feeds_out,
    }


def add_mirror_feed(filename: str, title: str, url: str) -> dict[str, Any]:
    filename = slugify_filename(filename.removesuffix(".xml"))
    title = title.strip() or filename.removesuffix(".xml")
    url = url.strip()
    if not url:
        return {"ok": False, "error": "Feed URL is required."}

    cfg = load_mirror_config()
    feeds = cfg.get("feeds", [])
    for existing in feeds:
        if existing["file"] == filename:
            existing["title"] = title
            existing["url"] = url
            save_mirror_config(cfg)
            return {"ok": True, "updated": True, "file": filename, "state": get_mirror_state()}

    feeds.append({"file": filename, "title": title, "url": url})
    cfg["feeds"] = feeds
    save_mirror_config(cfg)
    return {"ok": True, "updated": False, "file": filename, "state": get_mirror_state()}


def remove_mirror_feed(filename: str) -> dict[str, Any]:
    cfg = load_mirror_config()
    before = len(cfg.get("feeds", []))
    cfg["feeds"] = [f for f in cfg.get("feeds", []) if f["file"] != filename]
    if len(cfg["feeds"]) == before:
        return {"ok": False, "error": f"Feed {filename} not found."}
    save_mirror_config(cfg)
    return {"ok": True, "state": get_mirror_state()}


def push_and_deploy(commit_msg: str = "Update feeds.json via RSS Feed Studio") -> dict[str, Any]:
    """Commit feeds.json if changed and push to GitHub (auto-triggers Pages workflow)."""
    rc, status_out, err = _run(["git", "-c", "safe.directory=*", "status", "--porcelain", "feeds.json"])
    if rc != 0:
        return {"ok": False, "error": f"Git status failed: {err}"}

    pushed = False
    if status_out:
        rc, _, err = _run(["git", "-c", "safe.directory=*", "add", "feeds.json"])
        if rc != 0:
            return {"ok": False, "error": f"git add failed: {err}"}
        rc, _, err = _run(["git", "-c", "safe.directory=*", "commit", "-m", commit_msg])
        if rc != 0:
            return {"ok": False, "error": f"git commit failed: {err}"}
        rc, out, err = _run(["git", "-c", "safe.directory=*", "push", "origin", "main"], timeout=45)
        if rc != 0:
            return {"ok": False, "error": f"git push failed: {err or out}"}
        pushed = True

    if not pushed:
        # Trigger manual workflow run if no feeds.json diff to push
        return trigger_workflow()

    return {
        "ok": True,
        "message": "Committed & pushed feeds.json — GitHub Actions is deploying your updated feeds (~1–2 min).",
        "state": get_mirror_state(),
    }


def trigger_workflow() -> dict[str, Any]:
    gh_bin = shutil.which("gh") or shutil.which("gh.exe")
    if not gh_bin:
        return {"ok": False, "error": "GitHub CLI (gh) is not installed on PATH."}
    rc, out, err = _run([gh_bin, "workflow", "run", "update-feeds.yml", "--repo", GH_REPO], timeout=30)
    if rc != 0:
        return {"ok": False, "error": err or out or "Failed to trigger workflow."}
    return {"ok": True, "message": "Triggered GitHub Actions workflow run.", "run_url": out}


def get_recent_runs() -> dict[str, Any]:
    gh_bin = shutil.which("gh") or shutil.which("gh.exe")
    if not gh_bin:
        return {"ok": False, "runs": [], "error": "gh CLI not found"}
    rc, out, err = _run(
        [
            gh_bin,
            "run",
            "list",
            "--repo",
            GH_REPO,
            "--limit",
            "5",
            "--json",
            "databaseId,status,conclusion,displayTitle,createdAt,url",
        ],
        timeout=20,
    )
    if rc != 0:
        return {"ok": False, "runs": [], "error": err}
    try:
        return {"ok": True, "runs": json.loads(out)}
    except Exception as exc:
        return {"ok": False, "runs": [], "error": str(exc)}


def test_local_fetch(filename: str) -> dict[str, Any]:
    rc, out, err = _run(
        [sys.executable, str(FETCH_SCRIPT), "--only", filename, "--out-dir", str(REPO_ROOT / "public")],
        timeout=45,
    )
    return {"ok": rc == 0, "stdout": out, "stderr": err}
