"use strict";

const $ = (s) => document.querySelector(s);
const app = $("#app");
const video = $("#video");
const browseBody = $("#browseBody");
const chipsEl = $("#chips");
const statusEl = $("#status");
const nowName = $("#nowName");
const spinner = $("#spinner");
const searchEl = $("#search");

let tab = "live";
let hls = null;
let data = { live: null, movies: null, shows: null };
let activeChip = { live: "All" };
let profiles = [];
let profile = null;
let progMap = {};          // "movie:ID" / "series:ID" -> progress record
let playing = null;        // current media descriptor
let resumePos = 0;
let saveTimer = null;

const remember = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const recall = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const esc = (s) => (s || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

function api(path) {
  const sep = path.includes("?") ? "&" : "?";
  return path + sep + "p=" + encodeURIComponent(profile ? profile.id : "");
}
async function getJSON(u) { const r = await fetch(u); const d = await r.json(); if (d && d.error) throw new Error(d.error); return d; }

// ===== profiles ==============================================================
async function initProfiles() {
  try { profiles = await getJSON("/api/profiles"); } catch (e) { profiles = []; }
  const savedId = recall("profileId");
  const saved = profiles.find((p) => p.id === savedId);
  if (saved) { setProfile(saved); } else { showPicker(); }
}
function setProfile(p) {
  profile = p;
  remember("profileId", p.id);
  document.cookie = "profile=" + encodeURIComponent(p.id) + ";path=/;max-age=31536000";
  const av = $("#profileBtn");
  av.textContent = (p.name || "?").slice(0, 1).toUpperCase();
  av.style.background = p.color || "#4f8cff";
  $("#profilePicker").classList.remove("open");
  data = { live: null, movies: null, shows: null };
  loadTab();
}
let editMode = false;
function showPicker() {
  const grid = $("#profileGrid");
  grid.innerHTML = "";
  for (const p of profiles) {
    const b = document.createElement("button");
    b.className = "profile" + (p.kind === "kids" ? " kids" : "") + (editMode ? " editing" : "");
    b.innerHTML = `<span class="pav" style="background:${esc(p.color)}">${editMode ? "✎" : esc((p.name || "?").slice(0, 1).toUpperCase())}</span>
                   <span class="pnm">${esc(p.name)}</span>${p.kind === "kids" ? '<span class="kbadge">KIDS</span>' : ""}`;
    b.addEventListener("click", () => editMode ? renameProfile(p) : setProfile(p));
    grid.appendChild(b);
  }
  $("#editProfiles").textContent = editMode ? "✓ Done" : "✎ Edit names";
  $("#profilePicker").classList.add("open");
}
async function renameProfile(p) {
  const name = window.prompt("Name for this profile:", p.name);
  if (!name || !name.trim()) return;
  try {
    profiles = await (await fetch("/api/profiles", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: p.id, name: name.trim() }) })).json();
  } catch (e) {}
  showPicker();
}
$("#editProfiles").addEventListener("click", () => { editMode = !editMode; showPicker(); });
$("#profileBtn").addEventListener("click", () => { editMode = false; showPicker(); });

// ===== Tesla mode ============================================================
function applyTesla(on) {
  document.body.classList.toggle("tesla", on);
  $("#teslaBtn").classList.toggle("on", on);
  remember("tesla", on ? "1" : "0");
}
$("#teslaBtn").addEventListener("click", () => applyTesla(!document.body.classList.contains("tesla")));
applyTesla(recall("tesla") === "1");

// ===== views =================================================================
function showPlayer() { app.classList.add("playing-view"); }
function showBrowse() { app.classList.remove("playing-view"); teardown(); }
$("#backBtn").addEventListener("click", showBrowse);

// ===== tabs ==================================================================
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
function switchTab(t) {
  tab = t;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
  searchEl.value = "";
  searchEl.placeholder = t === "live" ? "Search channels…" : t === "movies" ? "Search movies…" : "Search shows…";
  loadTab();
}

async function loadTab() {
  if (!profile) return;
  statusEl.style.display = "block"; statusEl.textContent = "Loading…";
  browseBody.querySelectorAll(".rail,.sky-group,.grid").forEach((e) => e.remove());
  try {
    try { progMap = await getJSON(api("/api/progress_all")); } catch (e) { progMap = {}; }
    if (tab === "live") {
      if (!data.live) data.live = await getJSON(api("/api/live"));
      renderLiveChips(); renderLive();
    } else {
      if (!data[tab]) {
        const base = await getJSON(api(tab === "movies" ? "/api/vod_rails" : "/api/series_rails"));
        let reco = [];
        try { reco = await getJSON(api("/api/reco?type=" + tab)); } catch (e) {}
        data[tab] = [...reco, ...base];
      }
      renderRails(data[tab]);
    }
    statusEl.style.display = "none";
  } catch (e) { statusEl.textContent = "Couldn't load: " + e.message; }
}

// ===== LIVE (Sky-style) ======================================================
const LIVE_ORDER = ["Entertainment", "Movies", "Sports", "Kids", "News", "Documentaries", "Music", "Other"];
function liveGenre(cat) {
  const c = (cat || "").toLowerCase();
  if (/kids|child|cartoon|disney|junior|\bfamily\b|nick|cbeebies|cbbc|boomerang/.test(c)) return "Kids";
  if (/sport|espn|sky sp|bt sport|tnt sport|football|racing|ufc|wwe|boxing|\bf1\b|golf|cricket|rugby|premier/.test(c)) return "Sports";
  if (/movie|cinema|\bfilm/.test(c)) return "Movies";
  if (/news|cnbc|bloomberg/.test(c)) return "News";
  if (/document|docu|history|discovery|nat geo|geographic|science/.test(c)) return "Documentaries";
  if (/music|mtv|vevo|\bhits\b|radio|kerrang|kiss|magic/.test(c)) return "Music";
  return "Entertainment";
}
function renderLiveChips() {
  chipsEl.innerHTML = "";
  for (const c of ["All", ...LIVE_ORDER]) {
    const b = document.createElement("button");
    b.className = "chip" + (c === activeChip.live ? " active" : "");
    b.textContent = c;
    b.addEventListener("click", () => { activeChip.live = c; renderLiveChips(); renderLive(); });
    chipsEl.appendChild(b);
  }
}
function renderLive() {
  const q = searchEl.value.trim().toLowerCase();
  browseBody.querySelectorAll(".sky-group,.grid").forEach((e) => e.remove());
  const groups = {};
  for (const ch of data.live) {
    if (q && !ch.name.toLowerCase().includes(q)) continue;
    const g = liveGenre(ch.cat);
    if (activeChip.live !== "All" && activeChip.live !== g) continue;
    (groups[g] = groups[g] || []).push(ch);
  }
  const frag = document.createDocumentFragment();
  let any = false;
  for (const g of LIVE_ORDER) {
    const list = groups[g]; if (!list || !list.length) continue;
    any = true;
    const sec = document.createElement("div");
    sec.className = "sky-group";
    sec.innerHTML = `<h3>${g} <span>${list.length}</span></h3>`;
    const wrap = document.createElement("div"); wrap.className = "sky-list";
    for (const ch of list.slice(0, 600)) wrap.appendChild(liveRow(ch));
    sec.appendChild(wrap); frag.appendChild(sec);
  }
  browseBody.appendChild(frag);
  statusEl.style.display = any ? "none" : "block";
  if (!any) statusEl.textContent = "Nothing here.";
}
function liveRow(ch) {
  const row = document.createElement("button");
  row.className = "sky-row";
  const num = `<span class="num">${ch.num || "•"}</span>`;
  const logo = ch.logo ? `<img class="logo" loading="lazy" src="${esc(ch.logo)}" onerror="this.style.visibility='hidden'">` : `<span class="logo ph">📺</span>`;
  row.innerHTML = `${num}${logo}<span class="cname">${esc(ch.name)}</span><span class="play">▶</span>`;
  row.addEventListener("click", () => startPlaying({ kind: "live", id: ch.id, name: ch.name, cat: ch.cat }, 0));
  return row;
}

// ===== MOVIES / SHOWS (rails + posters) ======================================
function renderRails(rails) {
  browseBody.querySelectorAll(".rail,.grid").forEach((e) => e.remove());
  const frag = document.createDocumentFragment();
  for (const r of rails) {
    const sec = document.createElement("div"); sec.className = "rail";
    sec.innerHTML = `<h3>${esc(r.title)}</h3>`;
    const strip = document.createElement("div"); strip.className = "strip";
    for (const it of r.items) strip.appendChild(poster(it));
    sec.appendChild(strip); frag.appendChild(sec);
  }
  browseBody.appendChild(frag);
}
function poster(it) {
  const card = document.createElement("button");
  card.className = "poster";
  const key = (it.series ? "series:" : "movie:") + it.id;
  const pr = progMap[key];
  let badge = "", bar = "";
  if (pr && pr.done) badge = `<span class="seen">✓</span>`;
  else if (pr && pr.dur && pr.pos) bar = `<span class="pbar"><i style="width:${Math.min(100, pr.pos / pr.dur * 100)}%"></i></span>`;
  const img = it.logo ? `<img loading="lazy" src="${esc(it.logo)}" onerror="this.parentNode.classList.add('noimg')">` : "";
  card.innerHTML = `<div class="pimg">${img}<span class="pph">${it.series ? "📺" : "🎬"}</span>${badge}${bar}</div>
                    <div class="pname">${esc(it.name)}</div>`;
  card.addEventListener("click", () => {
    if (it.resume) {                       // Continue Watching card
      if (it.resume.kind === "episode")
        startPlaying({ kind: "series", id: it.id, name: it.name, cat: it.cat, logo: it.logo,
                       ep_id: it.resume.playId, ep_name: it.resume.label }, it.resume.pos || 0);
      else
        startPlaying({ kind: "movie", id: it.id, name: it.name, cat: it.cat, logo: it.logo }, it.resume.pos || 0);
    } else if (it.series) {
      openSeries(it);
    } else {
      startPlaying({ kind: "movie", id: it.id, name: it.name, cat: it.cat, logo: it.logo },
                   pr && !pr.done ? pr.pos : 0);
    }
  });
  return card;
}
function renderGrid(items) {
  browseBody.querySelectorAll(".rail,.grid").forEach((e) => e.remove());
  const grid = document.createElement("div"); grid.className = "grid";
  for (const it of items) grid.appendChild(poster(it));
  browseBody.appendChild(grid);
  statusEl.style.display = items.length ? "none" : "block";
  if (!items.length) statusEl.textContent = "No matches.";
}

// ===== playback + resume + progress =========================================
function startPlaying(media, pos) {
  playing = media;
  resumePos = pos || 0;
  const isHls = media.kind === "live";
  let url, label;
  if (media.kind === "live") { url = "/play/" + media.id + ".m3u8"; label = media.name; }
  else if (media.kind === "movie") { url = "/movie/" + media.id; label = media.name; }
  else { url = "/episode/" + media.ep_id; label = media.name + (media.ep_name ? " — " + media.ep_name : ""); }
  logWatch({ type: media.kind, id: media.id, name: media.name, cat: media.cat });
  beginPlay(url, label, isHls);
}
function logWatch(meta) {
  try { fetch(api("/api/watch"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(meta) }); } catch (e) {}
}
function saveProgress() {
  if (!playing || playing.kind === "live" || !video.duration) return;
  const body = { kind: playing.kind, id: playing.id, name: playing.name, cat: playing.cat,
                 logo: playing.logo || "", pos: video.currentTime, dur: video.duration };
  if (playing.kind === "series") {
    body.ep_id = playing.ep_id; body.ep_name = playing.ep_name;
    body.ep_num = playing.ep_num; body.season = playing.season;
  }
  try { fetch(api("/api/progress"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); } catch (e) {}
}
function beginPlay(url, label, isHls) {
  nowName.textContent = label;
  remember("lastLabel", label);
  showPlayer();
  spinner.classList.remove("hidden");
  teardown();
  const canNative = video.canPlayType("application/vnd.apple.mpegurl");
  const onMeta = () => {
    if (resumePos > 30 && (!video.duration || resumePos < video.duration * 0.95)) {
      try { video.currentTime = resumePos; } catch (e) {}
    }
    video.play().catch(() => {});
  };
  if (isHls && canNative) { video.src = url; video.addEventListener("loadedmetadata", onMeta, { once: true }); }
  else if (isHls && window.Hls && Hls.isSupported()) {
    hls = new Hls({ maxBufferLength: 30, manifestLoadingMaxRetry: 4, fragLoadingMaxRetry: 6, levelLoadingMaxRetry: 6 });
    hls.loadSource(url); hls.attachMedia(video);
    hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(() => {}));
    hls.on(Hls.Events.ERROR, (e, d) => {
      if (!d.fatal) return;
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR) hls.startLoad();
      else if (d.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
      else setTimeout(() => beginPlay(url, label, true), 2000);
    });
  } else { video.src = url; video.addEventListener("loadedmetadata", onMeta, { once: true }); }
  clearInterval(saveTimer);
  saveTimer = setInterval(saveProgress, 10000);
}
function teardown() {
  clearInterval(saveTimer);
  saveProgress();
  if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
  video.pause(); video.removeAttribute("src"); try { video.load(); } catch (e) {}
}
video.addEventListener("playing", () => spinner.classList.add("hidden"));
video.addEventListener("waiting", () => spinner.classList.remove("hidden"));
video.addEventListener("pause", saveProgress);
video.addEventListener("ended", saveProgress);

// ===== series modal ==========================================================
const modal = $("#seriesModal");
let currentSeries = null;
$("#seriesClose").addEventListener("click", () => modal.classList.remove("open"));
async function openSeries(s) {
  currentSeries = s;
  $("#seriesTitle").textContent = s.name;
  $("#seasonTabs").innerHTML = "";
  $("#episodes").innerHTML = "<div class='status'>Loading episodes…</div>";
  modal.classList.add("open");
  try {
    const d = await getJSON(api("/api/series_info?id=" + s.id));
    const seasons = d.seasons || [];
    if (!seasons.length) { $("#episodes").innerHTML = "<div class='status'>No episodes.</div>"; return; }
    seasons.forEach((se, i) => {
      const b = document.createElement("button");
      b.className = "chip" + (i === 0 ? " active" : "");
      b.textContent = "Season " + se.season;
      b.addEventListener("click", () => {
        document.querySelectorAll("#seasonTabs .chip").forEach((x) => x.classList.remove("active"));
        b.classList.add("active"); renderEpisodes(se, s);
      });
      $("#seasonTabs").appendChild(b);
    });
    renderEpisodes(seasons[0], s);
  } catch (e) { $("#episodes").innerHTML = "<div class='status'>Couldn't load: " + esc(e.message) + "</div>"; }
}
function renderEpisodes(se, s) {
  const wrap = $("#episodes"); wrap.innerHTML = "";
  for (const ep of se.episodes) {
    const b = document.createElement("button");
    b.className = "sky-row";
    b.innerHTML = `<span class="logo ph">▶</span><span class="cname">${esc(ep.title || ("Episode " + ep.num))}</span>`;
    b.addEventListener("click", () => {
      modal.classList.remove("open");
      startPlaying({ kind: "series", id: s.id, name: s.name, cat: s.cat, logo: s.logo,
                     ep_id: ep.id, ep_name: ep.title || ("Episode " + ep.num), ep_num: ep.num, season: se.season }, 0);
    });
    wrap.appendChild(b);
  }
}

// ===== search ================================================================
let searchT = null;
searchEl.addEventListener("input", () => { clearTimeout(searchT); searchT = setTimeout(doSearch, 250); });
async function doSearch() {
  const q = searchEl.value.trim();
  if (tab === "live") { renderLive(); return; }
  if (q.length < 2) { renderRails(data[tab] || []); return; }
  statusEl.style.display = "block"; statusEl.textContent = "Searching…";
  try {
    const items = await getJSON(api((tab === "movies" ? "/api/vod?q=" : "/api/series?q=") + encodeURIComponent(q)));
    renderGrid(items);
  } catch (e) { statusEl.textContent = "Search failed: " + e.message; }
}

// ===== boot ==================================================================
$("#refreshBtn").addEventListener("click", async () => {
  data = { live: null, movies: null, shows: null };
  if (tab === "live") { try { await fetch(api("/api/live?refresh=1")); } catch (e) {} }
  loadTab();
});
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
initProfiles();
