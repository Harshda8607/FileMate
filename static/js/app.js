(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon = n => `<svg class="ic"><use href="#i-${n}"/></svg>`;

const S = { status: null, res: { files: [], extractions: [], categories: {}, masked: true },
            filter: "All", q: "", fq: "", busy: false, prev: "idle", browsePath: "", browseParent: null, timer: null };

/* ---------- helpers ---------- */
async function api(url, opts = {}) {
  const o = { ...opts, headers: { "X-FileMate": "1", ...(opts.headers || {}) } };
  if (o.body && !(o.body instanceof FormData) && typeof o.body !== "string") { o.body = JSON.stringify(o.body); o.headers["Content-Type"] = "application/json"; }
  const r = await fetch(url, o);
  let d = {}; try { d = await r.json(); } catch (_) {}
  if (!r.ok) throw new Error(d.error || `Request failed (${r.status})`);
  return d;
}
function toast(msg, type = "info", ms = 5000) {
  const t = document.createElement("div");
  t.className = `toast ${type}`;
  t.innerHTML = `${icon(type === "error" ? "alert" : type === "success" ? "check" : "shield")}<div>${esc(msg)}</div>`;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), ms);
}
const fmtTime = s => s < 60 ? `${Number(s).toFixed(2)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
const fmtSize = b => b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
const fmtDate = iso => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const tbl = (head, rows, empty) => `<thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${
  rows.length ? rows.join("") : `<tr><td class="empty" colspan="${head.length}">${empty}</td></tr>`}</tbody>`;
function statusBadge(s) {
  const c = s.startsWith("Error") ? "err" : s.startsWith("Skipped") || s.includes("|") ? "warn" : "ok";
  return `<span class="badge ${c}" title="${esc(s)}">${esc(s.length > 46 ? s.slice(0, 44) + "…" : s)}</span>`;
}
const typeClass = t => "t-" + t.split(/[ /]/)[0];

/* ---------- navigation ---------- */
const TITLES = { dashboard: 1, organizer: 1, extractor: 1, history: 1, reports: 1, settings: 1 };
function go(view) {
  if (!TITLES[view]) view = "dashboard";
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + view));
  closeMenu();
  if (view === "history") loadHistory();
  if (view === "reports") loadReports();
  if (view === "settings") loadSettings();
  history.replaceState(null, "", "#" + view);
}
const closeMenu = () => { $("#sidebar").classList.remove("open"); $("#scrim").classList.remove("show"); };
$$(".nav-item").forEach(b => b.onclick = () => go(b.dataset.view));
$$("[data-go]").forEach(b => b.onclick = () => go(b.dataset.go));
$("#menuBtn").onclick = () => { $("#sidebar").classList.add("open"); $("#scrim").classList.add("show"); };
$("#scrim").onclick = closeMenu;

/* ---------- status + stats ---------- */
const STAT_DEFS = [
  ["scanned", "Total Files Scanned", "search", "rgba(47,123,255,.2)", "#8db4ff"],
  ["organized", "Files Organized", "folder", "rgba(139,92,246,.22)", "#c4b0ff"],
  ["emails", "Emails Extracted", "mail", "rgba(34,211,238,.16)", "#67e8f9"],
  ["txns", "Transaction IDs Found", "hash", "rgba(52,211,153,.16)", "#6ee7b7"],
  ["errors", "Processing Errors", "alert", "rgba(251,113,133,.16)", "#fda4af"],
  ["time", "Total Processing Time", "history", "rgba(251,191,36,.15)", "#fcd34d"],
];
function buildStats() {
  $("#statsGrid").innerHTML = STAT_DEFS.map(([k, l, i, bg, fg]) =>
    `<div class="stat glass" style="--tint:${bg};--tc:${fg}"><div class="ico">${icon(i)}</div><div class="num" id="st-${k}">0</div><div class="lbl">${l}</div></div>`).join("");
}
const shown = {};
function setNum(id, target, fmt = v => v) {
  const el = $("#st-" + id); if (!el) return;
  const from = shown[id] ?? 0; shown[id] = target;
  if (from === target || S.busy) { el.textContent = fmt(target); return; }
  const t0 = performance.now();
  (function tick(t) {
    const p = Math.min(1, (t - t0) / 600), e = 1 - Math.pow(1 - p, 3);
    el.textContent = fmt(from + (target - from) * e);
    if (p < 1) requestAnimationFrame(tick);
  })(t0);
}
function renderStatus(st) {
  S.status = st; S.busy = st.state === "scanning" || st.state === "processing";
  const pill = $("#statusPill");
  const map = { idle: ["ready", "Ready"], scanning: ["processing", "Processing"], processing: ["processing", "Processing"],
                completed: ["completed", "Completed"], failed: ["error", "Failed"] };
  const [k, label] = map[st.state] || map.idle;
  pill.dataset.state = k; $("#statusText").textContent = label;
  const pct = st.state === "idle" ? 0 : st.percent;
  $("#barFill").style.width = pct + "%"; $("#barFill").classList.toggle("live", S.busy);
  $("#progressPct").textContent = pct + "%";
  $("#progressLabel").textContent = S.busy ? (st.current ? `Processing ${st.current}` : "Scanning folder…")
    : st.state === "completed" ? st.message : st.state === "failed" ? st.message : "Waiting for a folder";
  const s = st.stats;
  setNum("scanned", s.scanned); setNum("organized", s.organized); setNum("emails", s.emails);
  setNum("txns", s.txns); setNum("errors", s.errors); setNum("time", st.elapsed, v => fmtTime(+v));
  $("#startBtn").disabled = S.busy;
  $("#dlBtn").classList.toggle("disabled", !st.has_report);
}
async function poll() {
  try {
    const st = await api("/api/status");
    const wasBusy = S.prev === "scanning" || S.prev === "processing";
    renderStatus(st);
    if (S.busy || wasBusy) await loadResults();
    if (wasBusy && !S.busy) finished(st);
    S.prev = st.state;
  } catch (e) { /* server briefly unavailable */ }
  S.timer = setTimeout(poll, S.busy ? 450 : 2500);
}
function finished(st) {
  if (st.state === "failed") return toast(st.message, "error", 8000);
  const s = st.stats;
  if (!st.total) toast("No files found to organize in that folder.", "warn");
  else toast(`Done in ${fmtTime(st.elapsed)}: ${s.organized} of ${st.total} files ${st.display_only ? "shown as organized (display only)" : "organized as copies"}${s.skipped ? ` (${s.skipped} already processed)` : ""}, ${s.emails} emails and ${s.txns} transaction IDs found. Nothing on your computer was changed.`, "success", 9000);
  if (s.errors) toast(`${s.errors} item(s) had problems. See the status column for details.`, "error", 8000);
  loadHistory(); loadReports();
}

/* ---------- results ---------- */
async function loadResults() {
  S.res = await api("/api/results");
  renderRecent(); renderExtract(); renderFiles(); renderCats();
  $("#outPath").textContent = !S.res.output ? "" : S.res.display_only ? "Display only: no files were moved, copied or written. Paths shown are virtual." : "Organized copies are in: " + S.res.output;
}
function renderRecent() {
  const rows = S.res.files.slice(0, 8).map(f => `<tr><td title="${esc(f["File Name"])}">${esc(f["File Name"])}</td><td><span class="badge">${esc(f.category)}</span></td><td>${statusBadge(f["Processing Status"])}</td></tr>`);
  $("#recentTable").innerHTML = tbl(["File", "Category", "Status"], rows, "No files processed yet. Choose a folder and press Start Automation.");
  const ex = S.res.extractions.slice(0, 8).map(e => `<tr><td><span class="badge ${typeClass(e.type)}">${esc(e.type)}</span></td><td class="mono" title="${esc(e.value)}">${esc(e.value)}</td></tr>`);
  $("#extractTableMini").innerHTML = tbl(["Type", "Value"], ex, "Nothing extracted yet.");
}
function renderFiles() {
  const q = S.fq.toLowerCase();
  const rows = S.res.files.filter(f => !q || (f["File Name"] + f.category).toLowerCase().includes(q)).map(f =>
    `<tr><td title="${esc(f["File Name"])}">${esc(f["File Name"])}</td><td class="mono">${esc(f["File Extension"])}</td><td>${esc(f.category)}</td><td class="mono" title="${esc(f["Organized Location"])}">${esc(f["Organized Location"])}</td><td>${statusBadge(f["Processing Status"])}</td></tr>`);
  $("#filesTable").innerHTML = tbl(["File", "Ext", "Category", "Organized to", "Status"], rows, "No files to show yet.");
}
function renderCats() {
  const c = S.res.categories, max = Math.max(1, ...Object.values(c));
  $("#catGrid").innerHTML = Object.entries(c).map(([k, v]) =>
    `<div class="cat glass"><b>${v}</b><span>${esc(k)}</span><div class="meter"><i style="width:${v / max * 100}%"></i></div></div>`).join("");
}
function renderExtract() {
  const types = ["All", ...new Set(S.res.extractions.map(e => e.type))];
  if (!types.includes(S.filter)) S.filter = "All";
  $("#typeChips").innerHTML = types.map(t => `<button class="chip ${t === S.filter ? "on" : ""}" data-t="${esc(t)}">${esc(t)}</button>`).join("");
  $$("#typeChips .chip").forEach(b => b.onclick = () => { S.filter = b.dataset.t; renderExtract(); });
  const q = S.q.toLowerCase();
  const rows = S.res.extractions.filter(e => (S.filter === "All" || e.type === S.filter) && (!q || (e.value + e.file).toLowerCase().includes(q)))
    .slice(0, 1000).map(e => `<tr><td><span class="badge ${typeClass(e.type)}">${esc(e.type)}</span></td><td class="mono" title="${esc(e.value)}">${esc(e.value)}</td><td title="${esc(e.file)}">${esc(e.file)}</td><td>${e.line}</td></tr>`);
  $("#extractTable").innerHTML = tbl(["Type", "Value", "Source file", "Line"], rows, "No extracted records yet. Run an automation on a folder with TXT, LOG or CSV files.");
  $("#maskNote").textContent = S.res.masked ? "Sensitive values are masked. You can change this in Settings." : "Masking is off: full values are shown.";
}
$("#extSearch").oninput = e => { S.q = e.target.value; renderExtract(); };
$("#fileSearch").oninput = e => { S.fq = e.target.value; renderFiles(); };

/* ---------- history / reports ---------- */
async function loadHistory() {
  try {
    const h = await api("/api/history");
    const rows = h.map(r => `<tr><td>${esc(fmtDate(r.time))}</td><td class="mono" title="${esc(r.source)}">${esc(r.source)}</td><td class="mono" title="${esc(r.output || "")}">${esc(r.output || "-")}</td><td>${r.scanned}</td><td>${r.organized}</td><td>${r.emails}</td><td>${r.txns}</td><td>${r.errors ? `<span class="badge err">${r.errors}</span>` : 0}</td><td>${fmtTime(r.duration)}</td><td>${
      r.removed ? `<span class="badge">Copies removed</span>` : r.removable ? `<button class="btn ghost" data-rm="${esc(r.id)}">${icon("undo")}Remove copies</button>` : "-"}</td></tr>`);
    $("#historyTable").innerHTML = tbl(["When", "Read from", "Organized copies in", "Scanned", "Organized", "Emails", "TXN IDs", "Errors", "Time", ""], rows, "No runs yet. Your first automation will appear here.");
    $$("[data-rm]").forEach(b => b.onclick = () => removeCopies(b.dataset.rm));
  } catch (e) { toast(e.message, "error"); }
}
async function removeCopies(id) {
  if (!confirm("Delete the organized copies from this run? Your original files are not affected.")) return;
  try {
    await api(`/api/history/${id}/remove`, { method: "POST" });
    toast("Organized copies removed. Your original files were not touched.", "success");
    loadHistory();
  } catch (e) { toast(e.message, "error"); }
}
async function loadReports() {
  try {
    const d = await api("/api/reports");
    const rows = d.reports.map(r => `<tr><td class="mono">${esc(r.name)}</td><td>${esc(fmtDate(r.modified * 1000))}</td><td>${fmtSize(r.size)}</td><td><a class="btn ghost" href="/api/download/${encodeURIComponent(r.name)}">${icon("down")}Download CSV</a></td></tr>`);
    $("#reportsTable").innerHTML = tbl(["Report", "Created", "Size", ""], rows, "No reports yet. A master CSV is generated after each run.");
    $("#dlBtn").classList.toggle("disabled", !d.has_latest);
  } catch (e) { toast(e.message, "error"); }
}

/* ---------- settings ---------- */
async function loadSettings() {
  try {
    const c = await api("/api/config"), s = c.settings;
    $("#setMask").checked = s.mask_sensitive; $("#wsPath").textContent = c.workspace; $("#setDisplay").checked = s.display_only; $("#setRec").checked = s.recursive;
    $("#setMax").value = s.max_text_mb; $("#setRoots").value = s.extra_roots.join("\n");
    $("#rootsHint").textContent = "Currently allowed: " + c.roots.join("  |  ");
    if (!$("#folderInput").value && c.roots[0]) $("#folderInput").placeholder = "e.g. " + c.roots[0] + "/Downloads";
  } catch (e) { toast(e.message, "error"); }
}
async function saveSetting(body, msg = "Settings saved.") {
  try { const r = await api("/api/settings", { method: "POST", body }); toast(msg, "success", 2500);
        $("#rootsHint").textContent = "Currently allowed: " + r.roots.join("  |  "); loadResults(); }
  catch (e) { toast(e.message, "error"); loadSettings(); }
}
$("#setDisplay").onchange = e => saveSetting({ display_only: e.target.checked });
$("#setMask").onchange = e => saveSetting({ mask_sensitive: e.target.checked });
$("#setRec").onchange = e => saveSetting({ recursive: e.target.checked });
$("#setMax").onchange = e => saveSetting({ max_text_mb: +e.target.value || 10 });
$("#saveRoots").onclick = () => saveSetting({ extra_roots: $("#setRoots").value.split("\n").map(s => s.trim()).filter(Boolean) }, "Allowed locations saved.");

/* ---------- folder browser ---------- */
const modal = (id, on) => { $("#" + id).hidden = !on; };
$$("[data-close]").forEach(b => b.onclick = () => b.closest(".modal").hidden = true);
$$(".modal").forEach(m => m.addEventListener("mousedown", e => { if (e.target === m) m.hidden = true; }));
document.addEventListener("keydown", e => { if (e.key === "Escape") $$(".modal").forEach(m => m.hidden = true); });

async function loadDir(p) {
  try {
    const d = await api("/api/browse?path=" + encodeURIComponent(p));
    S.browsePath = d.path; S.browseParent = d.parent;
    $("#curPath").textContent = d.path || "Allowed locations";
    $("#upBtn").style.visibility = d.parent === null ? "hidden" : "visible";
    $("#dirMeta").textContent = d.path ? `${d.files} file(s) in this folder` : "Choose a starting location";
    $("#pickBtn").disabled = !d.path;
    $("#dirList").innerHTML = d.dirs.length ? d.dirs.map(x =>
      `<li><button data-p="${esc(x.path)}">${icon("folder")}<span>${esc(x.name)}</span></button></li>`).join("")
      : `<li class="none">No sub-folders here.</li>`;
    $$("#dirList button").forEach(b => b.onclick = () => loadDir(b.dataset.p));
  } catch (e) { toast(e.message, "error"); }
}
$("#selectFolderBtn").onclick = async () => {
  modal("browserModal", true);
  const cur = $("#folderInput").value.trim();
  if (cur) { try { await api("/api/browse?path=" + encodeURIComponent(cur)); return loadDir(cur); } catch (_) {} }
  loadDir("");
};
$("#upBtn").onclick = () => loadDir(S.browseParent ?? "");
$("#pickBtn").onclick = () => { $("#folderInput").value = S.browsePath; localStorage.setItem("fm_folder", S.browsePath); modal("browserModal", false); };
$("#folderInput").oninput = e => localStorage.setItem("fm_folder", e.target.value);

/* ---------- start flow: preview -> confirm -> run ---------- */
let pending = null;
$("#startBtn").onclick = async () => {
  const path = $("#folderInput").value.trim();
  if (!path) return toast("Select a folder first.", "warn");
  $("#startBtn").disabled = true;
  try {
    const p = await api("/api/preview", { method: "POST", body: { path } });
    if (!p.total) { toast("That folder has no files to organize.", "warn"); return; }
    pending = p;
    $("#confirmLead").innerHTML = p.display_only
      ? `<b>${p.total}</b> file(s) in <b class="mono">${esc(p.path)}</b> will be read and shown as organized inside this app. <b>No files will be moved, copied or changed</b> anywhere on your computer.`
      : `<b>${p.total}</b> file(s) in <b class="mono">${esc(p.path)}</b> will be <b>copied</b> into category folders inside the FileMate workspace${p.recursive ? " (sub-folders included)" : ""}. Your original files are not changed.`;
    $("#confirmBtn").textContent = p.display_only ? "Show organized view" : "Organize copies";
    $("#planList").innerHTML = Object.entries(p.categories).filter(([, v]) => v).map(([k, v]) => `<div>${esc(k)}<span>${v}</span></div>`).join("")
      + `<div class="full" style="display:${p.conflicts ? "flex" : "none"}">${p.conflicts} name conflict(s): copies will be renamed, never overwritten.</div>`
      + `<div class="full" style="color:var(--mute)">${p.text_files} text file(s) will be scanned for data</div>`;
    $("#understandText").textContent = p.display_only ? "I understand this is a display only view and nothing on my computer will change." : "I understand my original files stay untouched and only copies are created in the app workspace.";
    $("#understand").checked = false; $("#confirmBtn").disabled = true;
    modal("confirmModal", true);
  } catch (e) { toast(e.message, "error"); }
  finally { $("#startBtn").disabled = S.busy; }
};
$("#understand").onchange = e => $("#confirmBtn").disabled = !e.target.checked;
$("#confirmBtn").onclick = async () => {
  modal("confirmModal", false);
  try {
    await api("/api/start", { method: "POST", body: { path: pending.path, confirm: true } });
    toast("Automation started.", "info", 2500);
    S.prev = "scanning"; clearTimeout(S.timer); poll();
  } catch (e) { toast(e.message, "error"); }
};

/* ---------- add content (upload / write text) ---------- */
let picked = [];
function showPane(k) {
  $$("[data-add]").forEach(b => b.classList.toggle("on", b.dataset.add === k));
  $("#addUpload").hidden = k !== "upload"; $("#addText").hidden = k !== "text";
}
$$("[data-add]").forEach(b => b.onclick = () => showPane(b.dataset.add));
function setPicked(list) {
  picked = [...list].slice(0, 200);
  $("#pickedList").innerHTML = picked.slice(0, 12).map(f => `<li title="${esc(f.name)}">${esc(f.name)}</li>`).join("")
    + (picked.length > 12 ? `<li>+${picked.length - 12} more</li>` : "");
  $("#uploadBtn").disabled = !picked.length;
}
$("#fileInput").onchange = e => setPicked(e.target.files);
const dz = $("#dropZone");
["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("over"); }));
dz.addEventListener("drop", e => setPicked(e.dataTransfer.files));
function afterAdd(r) {
  $("#folderInput").value = r.path; localStorage.setItem("fm_folder", r.path);
  $("#inboxHint").textContent = `Inbox: ${r.path} (${r.count} file${r.count === 1 ? "" : "s"} waiting)`;
  toast(`${r.added} file${r.added === 1 ? "" : "s"} added. The Inbox is selected, so press Start Automation.`, "success", 6000);
}
$("#uploadBtn").onclick = async () => {
  const fd = new FormData(); picked.forEach(f => fd.append("files", f));
  $("#uploadBtn").disabled = true;
  try { afterAdd(await api("/api/upload", { method: "POST", body: fd })); setPicked([]); $("#fileInput").value = ""; }
  catch (e) { toast(e.message, "error"); $("#uploadBtn").disabled = !picked.length; }
};
$("#textBtn").onclick = async () => {
  try {
    afterAdd(await api("/api/add-text", { method: "POST", body: { name: $("#textName").value.trim(), content: $("#textBody").value } }));
    $("#textBody").value = ""; $("#textName").value = "";
  } catch (e) { toast(e.message, "error"); }
};
api("/api/inbox").then(r => { if (r.count) $("#inboxHint").textContent = `Inbox: ${r.path} (${r.count} file${r.count === 1 ? "" : "s"} waiting)`; }).catch(() => {});

/* ---------- init ---------- */
buildStats();
$("#folderInput").value = localStorage.getItem("fm_folder") || "";
loadSettings(); loadResults(); loadReports();
go(location.hash.slice(1) || "dashboard");
poll();
})();
