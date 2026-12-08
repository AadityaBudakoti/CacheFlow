(() => {
  const tokenMeta = document.querySelector('meta[name="sweep-token"]');
  const SWEEP_TOKEN = tokenMeta ? tokenMeta.getAttribute("content") : "";

  if (window.location.search.includes("token=")) {
    const cleanUrl = window.location.pathname + window.location.hash;
    window.history.replaceState({}, document.title, cleanUrl);
  }

  const TIER_TITLES = {
    1: "Tier 1 — Core Temp & Trash",
    2: "Tier 2 — Windows & System Caches",
    3: "Tier 3 — Browser, App & GPU Caches",
    4: "Tier 4 — Developer & Package Caches",
  };

  let currentScan = null;
  let selectedIds = new Set();
  let cutoffHours = 24;
  let sweepPollTimer = null;
  let cachedInventory = null;
  let readonlyLoaded = false;

  function formatBytes(bytes) {
    let val = Math.max(0, Number(bytes) || 0);
    const units = ["B", "KB", "MB", "GB", "TB"];
    for (const unit of units) {
      if (val < 1024 || unit === "TB") {
        return unit === "B" ? `${Math.round(val)} B` : `${val.toFixed(2)} ${unit}`;
      }
      val /= 1024;
    }
    return "0 B";
  }

  function escapeHtml(text) {
    return String(text)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("X-Sweep-Token", SWEEP_TOKEN);
    if (options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const resp = await fetch(url, { ...options, headers });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || `Request failed (${resp.status})`);
    }
    return data;
  }

  function setupTabs() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById(btn.dataset.tab).classList.add("active");
        if (btn.dataset.tab === "readonlyTab" && !readonlyLoaded) {
          loadReadOnly();
        }
      });
    });
  }

  function updateSelectedMetric() {
    if (!currentScan) return;
    let total = 0;
    for (const t of currentScan.targets) {
      if (selectedIds.has(t.id)) {
        total += t.reclaimable_bytes || 0;
      }
    }
    document.getElementById("selectedReclaimable").textContent = formatBytes(total);
  }

  function renderScan(scan) {
    currentScan = scan;
    const adminBadge = document.getElementById("adminBadge");
    adminBadge.textContent = scan.is_admin ? "Elevated Admin" : "Standard Mode";
    adminBadge.className = scan.is_admin ? "badge badge-warn" : "badge badge-muted";

    document.getElementById("recentProtected").textContent =
      `${scan.total_skipped_recent_files} files (${formatBytes(scan.total_skipped_recent_bytes)})`;

    if (selectedIds.size === 0) {
      for (const t of scan.targets) {
        if (t.default_selected) selectedIds.add(t.id);
      }
    }

    const byTier = { 1: [], 2: [], 3: [], 4: [] };
    for (const t of scan.targets) {
      (byTier[t.tier] || byTier[4]).push(t);
    }

    const container = document.getElementById("targetsContainer");
    container.innerHTML = "";

    for (const tierNum of [1, 2, 3, 4]) {
      const list = byTier[tierNum];
      if (!list || list.length === 0) continue;

      const block = document.createElement("div");
      block.className = "tier-block";
      block.innerHTML = `<div class="tier-header">${escapeHtml(TIER_TITLES[tierNum])}</div>`;

      for (const t of list) {
        const row = document.createElement("div");
        row.className = "target-row";
        const checked = selectedIds.has(t.id) ? "checked" : "";
        const adminTag = t.requires_admin
          ? `<span class="badge badge-warn">Requires UAC</span>`
          : "";
        const ageTag = t.respect_age_filter
          ? `<span class="badge badge-muted">Age Guard</span>`
          : "";
        const hintHtml = t.running_app_hint
          ? `<div class="target-hint">${escapeHtml(t.running_app_hint)}</div>`
          : "";

        let statusText = `${t.reclaimable_files} items`;
        if (t.status === "requires_elevation") statusText = "UAC required to scan/clean";
        else if (t.status === "missing") statusText = "Not present on disk";
        else if (t.status === "empty") statusText = "Empty";

        row.innerHTML = `
          <div class="target-left">
            <input type="checkbox" data-target-id="${escapeHtml(t.id)}" ${checked} />
            <div>
              <div class="target-title">${escapeHtml(t.name)} ${adminTag} ${ageTag}</div>
              <div class="target-desc">${escapeHtml(t.description)}</div>
              ${hintHtml}
            </div>
          </div>
          <div class="target-size">
            <div class="target-bytes">${
              t.status === "requires_elevation" ? "—" : formatBytes(t.reclaimable_bytes)
            }</div>
            <div class="muted">${escapeHtml(statusText)}</div>
          </div>
        `;
        row.querySelector("input").addEventListener("change", (ev) => {
          if (ev.target.checked) selectedIds.add(t.id);
          else selectedIds.delete(t.id);
          updateSelectedMetric();
        });
        block.appendChild(row);
      }
      container.appendChild(block);
    }
    updateSelectedMetric();
  }

  async function loadScan() {
    const scan = await apiFetch(`/api/scan?cutoff_hours=${encodeURIComponent(cutoffHours)}`);
    renderScan(scan);
  }

  function renderCleanResult(data) {
    const rep = data.report;
    const card = document.getElementById("cleanResultCard");
    card.classList.remove("hidden");
    const hints = rep.results
      .filter((r) => r.lock_hint)
      .map((r) => `<li>${escapeHtml(r.lock_hint)}</li>`)
      .join("");
    const errs = (rep.errors || [])
      .map((e) => `<li class="muted">${escapeHtml(e)}</li>`)
      .join("");

    card.innerHTML = `
      <strong>Cleanup Complete:</strong> Freed <strong>${formatBytes(rep.total_freed_bytes)}</strong>
      (${rep.total_files_deleted} files, ${rep.total_dirs_removed} empty folders).
      Skipped ${rep.total_skipped_recent} recent files and ${rep.total_skipped_locked} locked files (${formatBytes(rep.total_skipped_locked_bytes)}).
      ${hints ? `<ul>${hints}</ul>` : ""}
      ${errs ? `<ul>${errs}</ul>` : ""}
    `;
  }

  function renderReadOnly(audit) {
    document.getElementById("readonlyTotals").textContent =
      `Downloads: ${audit.downloads_total_files} files (${formatBytes(audit.downloads_total_bytes)}) • ` +
      `Build folders: ${formatBytes(audit.total_build_bytes)}`;

    const buildEl = document.getElementById("buildArtifactsTable");
    if (!audit.build_artifacts.length) {
      buildEl.innerHTML = `<p class="muted">No validated build artifact folders found.</p>`;
    } else {
      buildEl.innerHTML = `
        <table>
          <thead><tr><th>Type</th><th>Project</th><th>Size</th><th>Action</th></tr></thead>
          <tbody>
            ${audit.build_artifacts
              .map(
                (item) => `
              <tr>
                <td>${escapeHtml(item.kind)}</td>
                <td><strong>${escapeHtml(item.project_name)}</strong><div class="path-cell muted">${escapeHtml(item.path)}</div></td>
                <td>${formatBytes(item.size_bytes)}</td>
                <td><button class="btn btn-secondary btn-sm reveal-btn" data-path="${escapeHtml(item.path)}">Reveal</button></td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      `;
    }

    const staleEl = document.getElementById("staleDownloadsTable");
    if (!audit.stale_installers.length) {
      staleEl.innerHTML = `<p class="muted">No stale installers/archives older than ${audit.stale_days} days.</p>`;
    } else {
      staleEl.innerHTML = `
        <table>
          <thead><tr><th>File</th><th>Age</th><th>Size</th><th>Action</th></tr></thead>
          <tbody>
            ${audit.stale_installers
              .map(
                (item) => `
              <tr>
                <td>${escapeHtml(item.name)}<div class="path-cell muted">${escapeHtml(item.path)}</div></td>
                <td>${item.age_days}d</td>
                <td>${formatBytes(item.size_bytes)}</td>
                <td><button class="btn btn-secondary btn-sm reveal-btn" data-path="${escapeHtml(item.path)}">Reveal</button></td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      `;
    }

    const largestEl = document.getElementById("largestDownloadsTable");
    if (!audit.largest_downloads.length) {
      largestEl.innerHTML = `<p class="muted">Downloads folder is empty.</p>`;
    } else {
      largestEl.innerHTML = `
        <table>
          <thead><tr><th>File</th><th>Age</th><th>Size</th><th>Action</th></tr></thead>
          <tbody>
            ${audit.largest_downloads
              .map(
                (item) => `
              <tr>
                <td>${escapeHtml(item.name)}<div class="path-cell muted">${escapeHtml(item.path)}</div></td>
                <td>${item.age_days}d</td>
                <td>${formatBytes(item.size_bytes)}</td>
                <td><button class="btn btn-secondary btn-sm reveal-btn" data-path="${escapeHtml(item.path)}">Reveal</button></td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      `;
    }

    document.querySelectorAll(".reveal-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch("/api/reveal", {
            method: "POST",
            body: JSON.stringify({ path: btn.dataset.path }),
          });
        } catch (err) {
          alert(err.message);
        }
      });
    });
  }

  async function loadReadOnly() {
    const staleDays = Number(document.getElementById("staleDaysInput").value) || 30;
    document.getElementById("readonlyTotals").textContent = "Scanning Downloads & project folders...";
    const audit = await apiFetch(`/api/readonly?stale_days=${encodeURIComponent(staleDays)}`);
    readonlyLoaded = true;
    renderReadOnly(audit);
  }

  function renderPathTable(containerId, items, query) {
    const el = document.getElementById(containerId);
    const q = (query || "").trim().toLowerCase();
    const filtered = q ? items.filter((i) => i.path.toLowerCase().includes(q)) : items;
    if (!filtered.length) {
      el.innerHTML = `<p class="muted">No matching indexed entries.</p>`;
      return;
    }
    el.innerHTML = `
      <table>
        <thead><tr><th>Path</th><th>Size</th><th>Action</th></tr></thead>
        <tbody>
          ${filtered
            .slice(0, 100)
            .map(
              (item) => `
            <tr>
              <td class="path-cell">${escapeHtml(item.path)}</td>
              <td>${formatBytes(item.size_bytes)}</td>
              <td><button class="btn btn-secondary btn-sm reveal-inv-btn" data-path="${escapeHtml(item.path)}">Reveal</button></td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
    el.querySelectorAll(".reveal-inv-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch("/api/reveal", {
            method: "POST",
            body: JSON.stringify({ path: btn.dataset.path }),
          });
        } catch (err) {
          alert(err.message);
        }
      });
    });
  }

  function renderInventory(inv) {
    cachedInventory = inv;
    const banner = document.getElementById("firstRunBanner");
    if (!inv.has_baseline && (!inv.sweep_status || inv.sweep_status.status === "idle")) {
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }

    const meta = document.getElementById("inventoryMeta");
    const cards = document.getElementById("inventoryCards");
    if (!inv.latest) {
      meta.textContent = "No machine sweep snapshot saved yet. Click 'Start First-Run Machine Sweep' to create your baseline.";
      cards.innerHTML = "";
      renderPathTable("envFilesTable", [], "");
      renderPathTable("largeFilesTable", [], "");
      return;
    }

    const latest = inv.latest;
    meta.textContent =
      `Last swept ${new Date(latest.swept_at).toLocaleString()} (${latest.duration_sec}s) • ` +
      `${latest.total_files.toLocaleString()} user files (${formatBytes(latest.total_bytes)}) • ` +
      `OneDrive/Cloud placeholders skipped: ${latest.cloud_placeholders_count.toLocaleString()}`;

    const labels = [
      ["images", "Images"],
      ["audio", "Audio"],
      ["video", "Video"],
      ["documents", "Documents"],
      ["archives", "Archives / Installers"],
      ["env_files", ".env Files"],
    ];

    cards.innerHTML = labels
      .map(([key, title]) => {
        const count = latest.counts[key] || 0;
        const size = latest.sizes[key] || 0;
        const d = inv.deltas && inv.deltas[key] ? inv.deltas[key] : null;
        const deltaText =
          d && (d.count_delta !== 0 || d.bytes_delta !== 0)
            ? `<div class="muted">Delta: ${d.count_delta >= 0 ? "+" : ""}${d.count_delta} (${formatBytes(Math.abs(d.bytes_delta))})</div>`
            : `<div class="muted">Baseline snapshot</div>`;
        return `
          <div class="stat-card">
            <h4>${escapeHtml(title)}</h4>
            <div class="big">${count.toLocaleString()}</div>
            <div>${formatBytes(size)}</div>
            ${deltaText}
          </div>`;
      })
      .join("");

    renderPathTable("envFilesTable", inv.env_files || [], document.getElementById("envFilterInput").value);
    renderPathTable("largeFilesTable", inv.large_files || [], document.getElementById("largeFilterInput").value);
  }

  async function loadInventory() {
    const inv = await apiFetch("/api/inventory");
    renderInventory(inv);
    if (inv.sweep_status && inv.sweep_status.status === "running") {
      showSweepProgress(inv.sweep_status);
      startSweepPolling();
    }
  }

  function showSweepProgress(status) {
    document.getElementById("firstRunBanner").classList.add("hidden");
    const card = document.getElementById("sweepProgressBar");
    card.classList.remove("hidden");
    document.getElementById("sweepProgressText").textContent =
      status.current_root ? `Scanning ${status.current_root}` : "Scanning...";
    document.getElementById("sweepLiveCounts").textContent =
      `${(status.files_scanned || 0).toLocaleString()} user files (${formatBytes(status.total_bytes || 0)}) • ` +
      `Images: ${status.counts?.images || 0}, Audio: ${status.counts?.audio || 0}, Video: ${status.counts?.video || 0}, .env: ${status.counts?.env_files || 0}`;
  }

  function startSweepPolling() {
    if (sweepPollTimer) clearInterval(sweepPollTimer);
    sweepPollTimer = setInterval(async () => {
      try {
        const res = await apiFetch("/api/sweep/status");
        const st = res.sweep_status;
        if (st.status === "running") {
          showSweepProgress(st);
        } else {
          clearInterval(sweepPollTimer);
          sweepPollTimer = null;
          document.getElementById("sweepProgressBar").classList.add("hidden");
          if (res.inventory) renderInventory(res.inventory);
          else await loadInventory();
        }
      } catch {
        clearInterval(sweepPollTimer);
      }
    }, 600);
  }

  async function startMachineSweep() {
    try {
      const res = await apiFetch("/api/sweep/start", { method: "POST", body: JSON.stringify({}) });
      showSweepProgress(res.sweep_status);
      startSweepPolling();
    } catch (err) {
      alert(err.message);
    }
  }

  function renderHistory(history) {
    document.getElementById("lifetimeBadge").textContent =
      `Lifetime Freed: ${formatBytes(history.lifetime_freed_bytes)}`;
    document.getElementById("historySummary").textContent =
      `${history.total_runs} cleanup runs • ${history.lifetime_files_deleted.toLocaleString()} files removed • Log: ${history.jsonl_path}`;

    const el = document.getElementById("historyTable");
    if (!history.runs.length) {
      el.innerHTML = `<p class="muted">No cleanups logged yet.</p>`;
      return;
    }
    el.innerHTML = `
      <table>
        <thead>
          <tr><th>Timestamp</th><th>Mode</th><th>Age Cutoff</th><th>Freed</th><th>Deleted</th><th>Skipped (Recent / Locked)</th></tr>
        </thead>
        <tbody>
          ${history.runs
            .map(
              (r) => `
            <tr>
              <td>${escapeHtml(new Date(r.executed_at).toLocaleString())}</td>
              <td>${r.elevated ? "Elevated" : "Standard"}</td>
              <td>${r.cutoff_hours}h</td>
              <td><strong>${formatBytes(r.freed_bytes)}</strong></td>
              <td>${r.files_deleted.toLocaleString()}</td>
              <td>${r.skipped_recent} / ${r.skipped_locked}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  async function loadHistory() {
    const history = await apiFetch("/api/history");
    renderHistory(history);
  }

  function bindEvents() {
    document.querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        cutoffHours = Number(chip.dataset.hours) || 0;
        document.getElementById("customAgeInput").value = cutoffHours;
        loadScan();
      });
    });

    document.getElementById("applyAgeBtn").addEventListener("click", () => {
      document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
      cutoffHours = Math.max(0, Number(document.getElementById("customAgeInput").value) || 0);
      loadScan();
    });

    document.getElementById("cleanSelectedBtn").addEventListener("click", async () => {
      const ids = Array.from(selectedIds);
      if (!ids.length) {
        alert("Select at least one target to clean.");
        return;
      }
      const btn = document.getElementById("cleanSelectedBtn");
      btn.disabled = true;
      btn.textContent = "Cleaning...";
      try {
        const data = await apiFetch("/api/clean", {
          method: "POST",
          body: JSON.stringify({ target_ids: ids, cutoff_hours: cutoffHours }),
        });
        renderCleanResult(data);
        renderHistory(data.history);
        await loadScan();
      } catch (err) {
        alert(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Clean Selected";
      }
    });

    document.getElementById("refreshAllBtn").addEventListener("click", async () => {
      const jobs = [loadScan(), loadInventory(), loadHistory()];
      if (readonlyLoaded) jobs.push(loadReadOnly());
      await Promise.all(jobs);
    });
    document.getElementById("refreshReadonlyBtn").addEventListener("click", loadReadOnly);
    document.getElementById("startFirstSweepBtn").addEventListener("click", startMachineSweep);
    document.getElementById("resweepBtn").addEventListener("click", startMachineSweep);
    document.getElementById("dismissBannerBtn").addEventListener("click", () => {
      document.getElementById("firstRunBanner").classList.add("hidden");
    });
    document.getElementById("cancelSweepBtn").addEventListener("click", async () => {
      await apiFetch("/api/sweep/cancel", { method: "POST", body: JSON.stringify({}) });
    });
    document.getElementById("envFilterInput").addEventListener("input", (e) => {
      if (cachedInventory) renderPathTable("envFilesTable", cachedInventory.env_files || [], e.target.value);
    });
    document.getElementById("largeFilterInput").addEventListener("input", (e) => {
      if (cachedInventory) renderPathTable("largeFilesTable", cachedInventory.large_files || [], e.target.value);
    });
    document.getElementById("stopServerBtn").addEventListener("click", async () => {
      try {
        await apiFetch("/api/shutdown", { method: "POST", body: JSON.stringify({}) });
        document.body.innerHTML =
          '<div class="app-shell"><h2>DiskSweep server stopped cleanly.</h2><p class="muted">You may close this tab.</p></div>';
      } catch (err) {
        alert(err.message);
      }
    });
  }

  async function init() {
    setupTabs();
    bindEvents();
    await Promise.all([loadScan(), loadInventory(), loadHistory()]);
  }

  init().catch((err) => {
    console.error(err);
  });
})();
