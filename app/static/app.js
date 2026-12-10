(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  let bulkItems = [];
  let historyItems = [];
  let mirrorState = null;
  let deployPollTimer = null;
  let watchingDeploy = false;

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg, kind = "") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("#toastStack").appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.2s";
      setTimeout(() => el.remove(), 220);
    }, 3000);
  }

  async function api(path, body = null) {
    const opts = body !== null
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { method: "GET" };
    const res = await fetch(path, opts);
    return res.json();
  }

  async function copyText(text, label = "Copied to clipboard") {
    try {
      await navigator.clipboard.writeText(text);
      toast(label, "ok");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(label, "ok");
    }
  }

  async function openExternal(url) {
    await api("/api/open-url", { url });
  }

  // Heartbeat so server exits cleanly when desktop app window closes
  setInterval(() => {
    fetch("/api/heartbeat", { method: "POST", body: "{}" }).catch(() => {});
  }, 3500);
  window.addEventListener("beforeunload", () => {
    navigator.sendBeacon("/api/shutdown", "{}");
  });

  // Theme
  const savedTheme = localStorage.getItem("rss_studio_theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  $("#themeToggleBtn").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("rss_studio_theme", next);
  });

  // Tabs
  function switchTab(tab) {
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
    if (tab === "mirror") {
      loadMirror();
      loadRuns();
    } else if (tab === "history") {
      loadHistory();
    }
  }
  $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  $("#openInoreaderHomeBtn").addEventListener("click", () => openExternal("https://www.inoreader.com/"));

  // Input UX
  const urlInput = $("#urlInput");
  const clearBtn = $("#clearInputBtn");
  function syncClear() {
    clearBtn.classList.toggle("hidden", !urlInput.value);
  }
  urlInput.addEventListener("input", syncClear);
  clearBtn.addEventListener("click", () => {
    urlInput.value = "";
    syncClear();
    urlInput.focus();
  });

  $("#pasteBtn").addEventListener("click", async () => {
    try {
      const txt = await navigator.clipboard.readText();
      if (txt) {
        urlInput.value = txt.trim();
        syncClear();
        runDiscover();
      }
    } catch {
      toast("Clipboard read blocked — press Ctrl+V in the box", "err");
      urlInput.focus();
    }
  });

  $$(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      urlInput.value = chip.dataset.example;
      syncClear();
      runDiscover();
    });
  });

  // Discover
  $("#discoverForm").addEventListener("submit", (e) => {
    e.preventDefault();
    runDiscover();
  });

  async function runDiscover() {
    const url = urlInput.value.trim();
    if (!url) {
      toast("Paste a website or Reddit URL first", "err");
      urlInput.focus();
      return;
    }

    const btn = $("#discoverBtn");
    btn.disabled = true;
    btn.querySelector(".btn-label").textContent = "Checking…";
    $("#discoverLoading").classList.remove("hidden");
    $("#discoverMetaBar").classList.add("hidden");
    $("#discoverResults").innerHTML = "";

    try {
      const data = await api("/api/discover", {
        url,
        options: {
          reddit_limit: Number($("#optRedditLimit").value),
          reddit_after: $("#optRedditAfter").value || "2026-11-01",
          google_when: $("#optGoogleWhen").value,
          townnews_limit: Number($("#optTownnewsLimit").value),
          verify: true,
        },
      });

      if (!data.ok) {
        toast(data.error || "Discovery failed", "err");
        return;
      }

      renderDiscoverResult(data);
      loadHistory();
    } catch (err) {
      toast(`Error: ${err.message}`, "err");
    } finally {
      btn.disabled = false;
      btn.querySelector(".btn-label").textContent = "Find Feeds";
      $("#discoverLoading").classList.add("hidden");
    }
  }

  function badgeClass(text) {
    const t = text.toLowerCase();
    if (t.includes("verified") || t.includes("images")) return "badge-ok";
    if (t.includes("geo-blocked") || t.includes("mirror")) return "badge-warn";
    if (t.includes("arctic") || t.includes("recommended") || t.includes("post comments")) return "badge-accent";
    if (t.includes("google") || t.includes("youtube") || t.includes("github") || t.includes("telegram")) return "badge-info";
    return "";
  }

  function renderDiscoverResult(data) {
    const meta = data.meta || {};
    const metaBar = $("#discoverMetaBar");
    const chips = [
      `<span class="badge badge-info">${esc(meta.detected_platform || "Website")}</span>`,
      `<span class="muted">${esc(meta.input_url)}</span>`,
    ];
    if (meta.eu_geo_blocked) {
      chips.push(`<span class="badge badge-warn">EU Geo-Blocked (X-IPCountry)</span>`);
    }
    if (meta.cloudflare) {
      chips.push(`<span class="badge">Cloudflare</span>`);
    }
    chips.push(`<span class="muted" style="margin-left:auto">Checked ${esc(data.checked_at)}</span>`);
    metaBar.innerHTML = chips.join("");
    metaBar.classList.remove("hidden");

    const container = $("#discoverResults");
    const cands = data.candidates || [];
    if (!cands.length) {
      container.innerHTML = `<div class="empty-state">No feeds were found for this URL.</div>`;
      return;
    }

    container.innerHTML = "";
    cands.forEach((c, idx) => {
      const card = document.createElement("div");
      card.className = `feed-card ${c.recommended ? "recommended" : ""}`;

      const badges = [];
      if (c.recommended) badges.push(`<span class="badge badge-accent">★ Recommended</span>`);
      if (!c.verified) badges.push(`<span class="badge badge-err">Unverified (HTTP ${c.status_code || "?"})</span>`);
      (c.badges || []).forEach((b) => badges.push(`<span class="badge ${badgeClass(b)}">${esc(b)}</span>`));

      const mirrorBtn = `<button class="secondary-btn" data-action="mirror" title="Mirror this feed via GitHub Actions + Pages (adds caching, retries, and embedded images)">Add to GitHub Mirror</button>`;

      const previewBtn = (c.preview && c.preview.length)
        ? `<button class="ghost-btn" data-action="toggle-preview">${idx === 0 ? "Hide" : "Show"} Preview (${c.preview.length})</button>`
        : "";

      const previewHtml = (c.preview && c.preview.length)
        ? `<div class="preview-grid ${idx === 0 ? "" : "hidden"}" data-preview>
            ${c.preview.map((item) => `
              <div class="preview-item" data-open="${esc(item.link)}">
                ${item.image ? `<img class="preview-thumb" src="${esc(item.image)}" alt="" loading="lazy" onerror="this.style.display='none'" />` : ""}
                <div class="preview-body">
                  <div class="preview-title">${esc(item.title)}</div>
                  <div class="preview-meta">${esc([item.author, item.pub_date].filter(Boolean).join(" • "))}</div>
                  ${item.excerpt ? `<div class="preview-excerpt">${esc(item.excerpt)}</div>` : ""}
                </div>
              </div>
            `).join("")}
          </div>`
        : "";

      card.innerHTML = `
        <div class="feed-card-top">
          <div>
            <h3 class="feed-title">${esc(c.title)}</h3>
            <p class="feed-desc">${esc(c.description || "")}</p>
            <div class="badges-row">${badges.join("")}</div>
          </div>
        </div>

        <div class="feed-url-box">
          <div class="feed-url-text" title="${esc(c.url)}">${esc(c.url)}</div>
          <button class="secondary-btn" data-action="copy">Copy URL</button>
        </div>

        ${c.warning ? `<div class="feed-warning">${esc(c.warning)}</div>` : ""}

        <div class="feed-actions">
          <button class="primary-btn" data-action="inoreader">Subscribe in Inoreader</button>
          ${mirrorBtn}
          ${previewBtn}
          <button class="ghost-btn" data-action="open-raw">Open Raw Feed</button>
        </div>
        ${previewHtml}
      `;

      card.querySelector('[data-action="copy"]').addEventListener("click", () => copyText(c.url, "Feed URL copied!"));
      card.querySelector('[data-action="inoreader"]').addEventListener("click", () => openExternal(c.inoreader_url));
      card.querySelector('[data-action="open-raw"]').addEventListener("click", () => openExternal(c.url));

      const mBtn = card.querySelector('[data-action="mirror"]');
      if (mBtn) {
        mBtn.addEventListener("click", () => openMirrorModal(c));
      }

      const pBtn = card.querySelector('[data-action="toggle-preview"]');
      if (pBtn) {
        const grid = card.querySelector("[data-preview]");
        pBtn.addEventListener("click", () => {
          const hidden = grid.classList.toggle("hidden");
          pBtn.textContent = `${hidden ? "Show" : "Hide"} Preview (${c.preview.length})`;
        });
      }

      card.querySelectorAll(".preview-item[data-open]").forEach((el) => {
        el.addEventListener("click", () => {
          const target = el.getAttribute("data-open");
          if (target) openExternal(target);
        });
      });

      container.appendChild(card);
    });
  }

  // Mirror Modal
  function openMirrorModal(cand) {
    $("#modalMirrorFile").value = cand.suggested_mirror_file || "custom-feed.xml";
    $("#modalMirrorTitle").value = cand.title || "";
    $("#modalMirrorUrl").value = cand.url || "";
    $("#modalDeployNow").checked = true;
    $("#mirrorModal").classList.remove("hidden");
  }
  function closeMirrorModal() {
    $("#mirrorModal").classList.add("hidden");
  }
  $("#closeMirrorModalBtn").addEventListener("click", closeMirrorModal);
  $("#cancelMirrorModalBtn").addEventListener("click", closeMirrorModal);
  $("#mirrorModal").addEventListener("click", (e) => {
    if (e.target.id === "mirrorModal") closeMirrorModal();
  });

  $("#modalMirrorForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = $("#submitMirrorModalBtn");
    submitBtn.disabled = true;
    submitBtn.textContent = "Saving…";
    try {
      const addRes = await api("/api/mirror/add", {
        file: $("#modalMirrorFile").value.trim(),
        title: $("#modalMirrorTitle").value.trim(),
        url: $("#modalMirrorUrl").value.trim(),
      });
      if (!addRes.ok) {
        toast(addRes.error || "Failed to add feed", "err");
        return;
      }
      const pagesUrl = `${addRes.state.site_base_url}/${addRes.file}`;
      if ($("#modalDeployNow").checked) {
        submitBtn.textContent = "Pushing to GitHub…";
        const depRes = await api("/api/mirror/deploy", {
          message: `Add ${addRes.file} via RSS Feed Studio`,
        });
        if (!depRes.ok) {
          toast(`Saved locally, but push failed: ${depRes.error}`, "err");
        } else {
          await copyText(pagesUrl, "Pushed! URL copied — waiting ~1–2 min for GitHub Pages deploy…");
          startDeployWatch();
        }
      } else {
        toast(`Saved ${addRes.file} to feeds.json`, "ok");
      }
      closeMirrorModal();
      loadMirror();
      switchTab("mirror");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Add & Deploy";
    }
  });

  // GitHub Mirror Tab
  async function loadMirror() {
    try {
      const data = await api("/api/mirror");
      if (!data.ok) return;
      mirrorState = data;
      $("#mirrorCountPill").textContent = data.feeds.length;
      $("#mirrorLastUpdated").textContent = data.last_updated || "Unknown";
      $("#pagesSiteLink").textContent = data.site_base_url + "/";
      $("#mirrorDirtyBadge").classList.toggle("hidden", !data.dirty);

      const list = $("#mirrorList");
      if (!data.feeds.length) {
        list.innerHTML = `<div class="empty-state">No mirrored feeds in feeds.json yet.</div>`;
        return;
      }

      list.innerHTML = "";
      data.feeds.forEach((f) => {
        const isOk = f.live_status.startsWith("OK");
        const isCached = f.live_status.startsWith("Kept");
        const statusCls = isOk ? "badge-ok" : isCached ? "badge-warn" : "badge-info";

        const statusTip = isCached
          ? "Upstream temporarily rate-limited GitHub's runner, so your previous working feed was preserved automatically."
          : isOk
            ? "Fetched and published cleanly on GitHub Pages."
            : "Waiting for the next GitHub Actions deploy (~1–2 min after pushing).";

        const row = document.createElement("div");
        row.className = "mirror-row";
        row.innerHTML = `
          <div class="row-info">
            <div class="row-title">
              <span>${esc(f.title)}</span>
              <span class="badge ${statusCls}" title="${esc(statusTip)}">${esc(f.live_status)}</span>
            </div>
            <div class="row-url" title="${esc(f.pages_url)}">Pages: ${esc(f.pages_url)}</div>
            <div class="row-url" title="${esc(f.url)}">Source: ${esc(f.url)}</div>
          </div>
          <div class="row-actions">
            <button class="secondary-btn" data-act="copy" title="Copy the GitHub Pages RSS URL for Inoreader">Copy Pages URL</button>
            <button class="primary-btn" style="padding:8px 13px;font-size:0.84rem" data-act="inoreader" title="Open Inoreader in your default browser to subscribe to this feed">Inoreader</button>
            <button class="ghost-btn sm" data-act="test" title="Test fetching this source feed right now from this PC">Test</button>
            <button class="danger-btn" style="padding:6px 10px" data-act="remove" title="Remove this feed from feeds.json">Remove</button>
          </div>
        `;

        row.querySelector('[data-act="copy"]').addEventListener("click", () => copyText(f.pages_url, "GitHub Pages feed URL copied!"));
        row.querySelector('[data-act="inoreader"]').addEventListener("click", () => openExternal(f.inoreader_url));
        row.querySelector('[data-act="test"]').addEventListener("click", async (ev) => {
          const b = ev.target;
          b.disabled = true;
          b.textContent = "Testing…";
          const res = await api("/api/mirror/test", { file: f.file });
          b.disabled = false;
          b.textContent = "Test";
          if (res.ok) toast(res.stdout || `${f.file} fetched cleanly`, "ok");
          else toast(res.stderr || `Failed fetching ${f.file}`, "err");
        });
        row.querySelector('[data-act="remove"]').addEventListener("click", async () => {
          if (!confirm(`Remove ${f.file} from feeds.json?`)) return;
          const res = await api("/api/mirror/remove", { file: f.file });
          if (res.ok) {
            toast(`Removed ${f.file} (click Commit & Deploy to publish)`, "ok");
            loadMirror();
          } else {
            toast(res.error || "Remove failed", "err");
          }
        });
        list.appendChild(row);
      });
    } catch (err) {
      toast(`Failed loading mirror state: ${err.message}`, "err");
    }
  }

  $("#pagesSiteLink").addEventListener("click", (e) => {
    e.preventDefault();
    if (mirrorState) openExternal(mirrorState.site_base_url + "/");
  });

  $("#addMirrorForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await api("/api/mirror/add", {
      file: $("#mirrorFile").value.trim(),
      title: $("#mirrorTitle").value.trim(),
      url: $("#mirrorUrl").value.trim(),
    });
    if (res.ok) {
      toast(`Saved ${res.file} to feeds.json — click Commit & Deploy to publish`, "ok");
      $("#mirrorFile").value = "";
      $("#mirrorTitle").value = "";
      $("#mirrorUrl").value = "";
      loadMirror();
    } else {
      toast(res.error || "Could not save feed", "err");
    }
  });

  $("#refreshMirrorBtn").addEventListener("click", () => {
    loadMirror();
    loadRuns();
    toast("Refreshed live status", "ok");
  });

  $("#deployMirrorBtn").addEventListener("click", async () => {
    const btn = $("#deployMirrorBtn");
    btn.disabled = true;
    btn.textContent = "Deploying…";
    try {
      const res = await api("/api/mirror/deploy", {});
      if (res.ok) {
        toast(res.message || "Pushed! Watching GitHub Pages deployment (~1–2 min)…", "ok");
        loadMirror();
        startDeployWatch();
      } else {
        toast(res.error || "Deploy failed", "err");
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "Commit & Deploy";
    }
  });

  $("#triggerWorkflowBtn").addEventListener("click", async () => {
    const btn = $("#triggerWorkflowBtn");
    btn.disabled = true;
    btn.textContent = "Triggering…";
    try {
      const res = await api("/api/mirror/trigger", {});
      if (res.ok) {
        toast("GitHub Actions workflow started — watching deployment (~1–2 min)…", "ok");
        startDeployWatch();
      } else {
        toast(res.error || "Failed to trigger workflow", "err");
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "Run Actions Now";
    }
  });

  function startDeployWatch() {
    watchingDeploy = true;
    if (deployPollTimer) clearInterval(deployPollTimer);
    setTimeout(loadRuns, 3000);
    deployPollTimer = setInterval(async () => {
      const topState = await loadRuns();
      if (topState && topState !== "queued" && topState !== "in_progress") {
        clearInterval(deployPollTimer);
        deployPollTimer = null;
        if (watchingDeploy) {
          watchingDeploy = false;
          await loadMirror();
          if (topState === "success") {
            toast("Deploy complete! Your mirrored feeds are live on GitHub Pages.", "ok");
          } else {
            toast(`GitHub Actions run finished with status: ${topState}`, "err");
          }
        }
      }
    }, 10000);
  }

  async function loadRuns() {
    const el = $("#runsList");
    const data = await api("/api/mirror/runs");
    if (!data.ok || !data.runs.length) {
      el.innerHTML = `<span class="muted">${esc(data.error || "No recent runs found.")}</span>`;
      return null;
    }
    el.innerHTML = data.runs
      .map((r) => {
        const state = r.conclusion || r.status;
        const cls = state === "success" ? "badge-ok" : state === "failure" ? "badge-err" : "badge-warn";
        const when = (r.createdAt || "").replace("T", " ").replace("Z", " UTC");
        return `
          <div class="run-item">
            <div>
              <strong>${esc(r.displayTitle || "Update RSS Feeds")}</strong>
              <span class="muted" style="margin-left:8px">${esc(when)}</span>
            </div>
            <div style="display:flex;gap:8px;align-items:center">
              <span class="badge ${cls}">${esc(state)}</span>
              <button class="ghost-btn sm" data-run-url="${esc(r.url)}">View</button>
            </div>
          </div>
        `;
      })
      .join("");
    el.querySelectorAll("[data-run-url]").forEach((b) =>
      b.addEventListener("click", () => openExternal(b.getAttribute("data-run-url")))
    );
    const top = data.runs[0];
    return top ? (top.conclusion || top.status) : null;
  }
  $("#refreshRunsBtn").addEventListener("click", loadRuns);

  // Bulk Converter & OPML
  $("#bulkConvertBtn").addEventListener("click", async () => {
    const text = $("#bulkInput").value.trim();
    if (!text) {
      toast("Paste at least one subreddit or URL", "err");
      return;
    }
    const data = await api("/api/bulk", {
      text,
      reddit_mode: $("#bulkRedditMode").value,
      reddit_after: $("#optRedditAfter").value || "2026-11-01",
      reddit_limit: Number($("#optRedditLimit").value || 25),
      google_when: $("#optGoogleWhen").value || "7d",
    });
    bulkItems = data.items || [];
    $("#bulkCopyAllBtn").disabled = bulkItems.length === 0;
    $("#bulkDownloadOpmlBtn").disabled = bulkItems.length === 0;

    const list = $("#bulkResults");
    if (!bulkItems.length) {
      list.innerHTML = `<div class="empty-state">No subreddits or URLs detected.</div>`;
      return;
    }

    list.innerHTML = "";
    bulkItems.forEach((it) => {
      const row = document.createElement("div");
      row.className = "bulk-row";
      row.innerHTML = `
        <div class="row-info">
          <div class="row-title">${esc(it.title)}</div>
          <div class="row-url">${esc(it.feed_url)}</div>
        </div>
        <div class="row-actions">
          <button class="secondary-btn" data-act="copy">Copy</button>
          <button class="ghost-btn sm" data-act="inoreader">Inoreader</button>
        </div>
      `;
      row.querySelector('[data-act="copy"]').addEventListener("click", () => copyText(it.feed_url, `Copied ${it.title}`));
      row.querySelector('[data-act="inoreader"]').addEventListener("click", () => openExternal(it.inoreader_url));
      list.appendChild(row);
    });
    toast(`Converted ${bulkItems.length} feeds`, "ok");
  });

  $("#bulkCopyAllBtn").addEventListener("click", () => {
    const lines = bulkItems.map((it) => it.feed_url).join("\n");
    copyText(lines, `Copied ${bulkItems.length} feed URLs`);
  });

  async function downloadOpml(items, folder) {
    const res = await fetch("/api/opml", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, folder }),
    });
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "inoreader-feeds.opml";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    toast("Downloaded inoreader-feeds.opml (Import via Inoreader Settings → Import OPML)", "ok");
  }

  $("#bulkDownloadOpmlBtn").addEventListener("click", () => {
    downloadOpml(bulkItems, $("#bulkFolderName").value.trim() || "RSS Feed Studio");
  });

  // History
  async function loadHistory() {
    const data = await api("/api/history");
    historyItems = data.items || [];
    $("#historyCountPill").textContent = historyItems.length;
    renderHistory();
  }

  function renderHistory() {
    const q = ($("#historyFilter").value || "").toLowerCase();
    const filtered = historyItems.filter(
      (it) =>
        !q ||
        (it.best_title || "").toLowerCase().includes(q) ||
        (it.input_url || "").toLowerCase().includes(q) ||
        (it.best_url || "").toLowerCase().includes(q)
    );
    const list = $("#historyList");
    if (!filtered.length) {
      list.innerHTML = `<div class="empty-state">No saved history yet. Search any website or Reddit link to build your list.</div>`;
      return;
    }

    list.innerHTML = "";
    filtered.forEach((it) => {
      const row = document.createElement("div");
      row.className = "history-row";
      row.innerHTML = `
        <div class="row-info">
          <div class="row-title">
            <span>${esc(it.best_title || it.input_url)}</span>
            <span class="badge ${it.verified ? "badge-ok" : "badge-warn"}">${esc(it.platform || "Website")}</span>
            ${it.image_count ? `<span class="badge badge-ok">${it.image_count} images</span>` : ""}
            <span class="muted" style="font-size:0.75rem">${esc(it.saved_at || "")}</span>
          </div>
          <div class="row-url">${esc(it.best_url)}</div>
        </div>
        <div class="row-actions">
          <button class="secondary-btn" data-act="copy">Copy</button>
          <button class="ghost-btn sm" data-act="inoreader">Inoreader</button>
          <button class="ghost-btn sm" data-act="recheck">Re-check</button>
          <button class="danger-btn" style="padding:5px 9px" data-act="del">×</button>
        </div>
      `;
      row.querySelector('[data-act="copy"]').addEventListener("click", () => copyText(it.best_url, "Copied feed URL"));
      row.querySelector('[data-act="inoreader"]').addEventListener("click", () => openExternal(it.inoreader_url));
      row.querySelector('[data-act="recheck"]').addEventListener("click", () => {
        urlInput.value = it.input_url;
        syncClear();
        switchTab("discover");
        runDiscover();
      });
      row.querySelector('[data-act="del"]').addEventListener("click", async () => {
        const res = await api("/api/history/delete", { input_url: it.input_url });
        historyItems = res.items || [];
        $("#historyCountPill").textContent = historyItems.length;
        renderHistory();
      });
      list.appendChild(row);
    });
  }

  $("#historyFilter").addEventListener("input", renderHistory);
  $("#historyClearBtn").addEventListener("click", async () => {
    if (!confirm("Clear all local feed history?")) return;
    await api("/api/history/delete", {});
    historyItems = [];
    $("#historyCountPill").textContent = "0";
    renderHistory();
    toast("History cleared", "ok");
  });
  $("#historyExportOpmlBtn").addEventListener("click", () => {
    if (!historyItems.length) {
      toast("History is empty", "err");
      return;
    }
    const items = historyItems.map((h) => ({
      title: h.best_title || h.input_url,
      feed_url: h.best_url,
      html_url: h.input_url,
    }));
    downloadOpml(items, "RSS Feed Studio History");
  });

  // Default Reddit 'after' date dynamically to 7 days ago to keep Arctic Shift fast
  const afterInput = $("#optRedditAfter");
  if (afterInput) {
    const d = new Date(Date.now() - 7 * 86400 * 1000);
    afterInput.value = d.toISOString().slice(0, 10);
  }

  // Initial load
  loadMirror();
  loadHistory();
  urlInput.focus();
})();
