"use strict";

const $ = (s) => document.querySelector(s);
const video = $("#video");
const contentEl = $("#content");
const catsEl = $("#cats");
const statusEl = $("#listStatus");
const overlay = $("#overlay");
const spinner = $("#spinner");
const nowName = $("#nowName");
const drawer = $("#drawer");
const scrim = $("#scrim");
const searchEl = $("#search");

let tab = "live";
let hls = null;
let state = {
  live: { items: [], cats: [], activeCat: "All", loaded: false },
  movies: { items: [], cats: [], activeCat: "", loaded: false },
  shows: { items: [], cats: [], activeCat: "", loaded: false },
};

// ---- storage helpers --------------------------------------------------------
const remember = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const recall = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };

// ---- drawer -----------------------------------------------------------------
const openDrawer = () => { drawer.classList.add("open"); scrim.classList.add("show"); };
const closeDrawer = () => { drawer.classList.remove("open"); scrim.classList.remove("show"); };
$("#menuBtn").addEventListener("click", openDrawer);
scrim.addEventListener("click", closeDrawer);

function esc(s) {
  return (s || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}
async function getJSON(url) {
  const r = await fetch(url);
  const d = await r.json();
  if (d && d.error) throw new Error(d.error);
  return d;
}

// ---- tabs -------------------------------------------------------------------
document.querySelectorAll(".tab").forEach((b) => {
  b.addEventListener("click", () => switchTab(b.dataset.tab));
});
function switchTab(t) {
  tab = t;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
  searchEl.value = "";
  searchEl.placeholder = t === "live" ? "Search channels…" : t === "movies" ? "Search movies…" : "Search shows…";
  loadTab();
}

async function loadTab() {
  const st = state[tab];
  if (st.loaded) { renderCats(); renderContent(); return; }
  statusEl.style.display = "block";
  statusEl.textContent = "Loading…";
  try {
    if (tab === "live") {
      st.items = await getJSON("/api/live");
      st.cats = ["All", ...uniqueCats(st.items)];
      st.activeCat = "All";
    } else if (tab === "movies") {
      st.cats = await getJSON("/api/vod_cats");
      st.activeCat = st.cats[0] ? st.cats[0].id : "";
      st.items = st.activeCat ? await getJSON("/api/vod?cat=" + st.activeCat) : [];
    } else {
      st.cats = await getJSON("/api/series_cats");
      st.activeCat = st.cats[0] ? st.cats[0].id : "";
      st.items = st.activeCat ? await getJSON("/api/series?cat=" + st.activeCat) : [];
    }
    st.loaded = true;
    statusEl.style.display = "none";
    renderCats();
    renderContent();
  } catch (e) {
    statusEl.textContent = "Couldn't load: " + e.message;
  }
}

function uniqueCats(items) {
  const seen = new Set();
  for (const it of items) seen.add(it.cat);
  return [...seen].sort();
}

// ---- categories -------------------------------------------------------------
function renderCats() {
  const st = state[tab];
  catsEl.innerHTML = "";
  const list = tab === "live"
    ? st.cats.map((c) => ({ id: c, name: c }))
    : st.cats;
  for (const c of list) {
    const b = document.createElement("button");
    const id = tab === "live" ? c.name : c.id;
    b.className = "cat" + (id === st.activeCat ? " active" : "");
    b.textContent = c.name;
    b.addEventListener("click", () => selectCat(id));
    catsEl.appendChild(b);
  }
}

async function selectCat(id) {
  const st = state[tab];
  st.activeCat = id;
  renderCats();
  if (tab === "live") { renderContent(); return; }
  statusEl.style.display = "block"; statusEl.textContent = "Loading…";
  try {
    st.items = await getJSON((tab === "movies" ? "/api/vod?cat=" : "/api/series?cat=") + id);
    statusEl.style.display = "none";
    renderContent();
  } catch (e) { statusEl.textContent = "Couldn't load: " + e.message; }
}

// ---- content ----------------------------------------------------------------
function renderContent() {
  const st = state[tab];
  const q = (searchEl.value || "").trim().toLowerCase();
  contentEl.className = "content " + (tab === "live" ? "aslist" : "asgrid");
  contentEl.innerHTML = "";
  const frag = document.createDocumentFragment();
  let shown = 0;
  for (const it of st.items) {
    if (tab === "live" && st.activeCat !== "All" && it.cat !== st.activeCat) continue;
    if (q && !it.name.toLowerCase().includes(q)) continue;
    frag.appendChild(tab === "live" ? liveRow(it) : posterCard(it));
    if (++shown > 1200) break;
  }
  contentEl.appendChild(frag);
  if (!shown) { statusEl.style.display = "block"; statusEl.textContent = "Nothing here."; }
  else statusEl.style.display = "none";
}

function liveRow(c) {
  const row = document.createElement("button");
  row.className = "chan";
  row.dataset.id = c.id;
  const logo = c.logo
    ? `<img class="logo" loading="lazy" src="${esc(c.logo)}" onerror="this.style.visibility='hidden'">`
    : `<span class="logo ph">📺</span>`;
  row.innerHTML = `${logo}<span class="cname">${esc(c.name)}</span>`;
  row.addEventListener("click", () => playLive(c));
  return row;
}

function posterCard(it) {
  const card = document.createElement("button");
  card.className = "poster";
  const img = it.logo
    ? `<img loading="lazy" src="${esc(it.logo)}" onerror="this.parentNode.classList.add('noimg')">`
    : "";
  card.innerHTML = `<div class="pimg">${img}<span class="pph">${tab === "movies" ? "🎬" : "📺"}</span></div>
                    <div class="pname">${esc(it.name)}</div>`;
  card.addEventListener("click", () => tab === "movies" ? playMovie(it) : openSeries(it));
  return card;
}

// ---- playback ---------------------------------------------------------------
function beginPlay(url, label, isHls) {
  nowName.textContent = label;
  remember("lastLabel", label);
  overlay.classList.add("hidden");
  spinner.classList.remove("hidden");
  closeDrawer();
  teardown();
  if (isHls && window.Hls && Hls.isSupported()) {
    hls = new Hls({ maxBufferLength: 30, manifestLoadingMaxRetry: 4,
                    fragLoadingMaxRetry: 6, levelLoadingMaxRetry: 6 });
    hls.loadSource(url); hls.attachMedia(video);
    hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(() => {}));
    hls.on(Hls.Events.ERROR, (e, d) => {
      if (!d.fatal) return;
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR) hls.startLoad();
      else if (d.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
      else setTimeout(() => beginPlay(url, label, true), 2000);
    });
  } else {
    video.src = url;
    video.addEventListener("loadedmetadata", () => video.play().catch(() => {}), { once: true });
  }
}
function playLive(c) { markPlaying(c.id); beginPlay("/play/" + c.id + ".m3u8", c.name, true); }
function playMovie(m) { beginPlay("/movie/" + m.id, m.name, false); }
function playEpisode(ep, seriesName) { beginPlay("/episode/" + ep.id, seriesName + " — " + (ep.title || ""), false); }

function markPlaying(id) {
  document.querySelectorAll(".chan.playing").forEach((e) => e.classList.remove("playing"));
  const r = document.querySelector('.chan[data-id="' + id + '"]');
  if (r) r.classList.add("playing");
}
function teardown() {
  if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
  video.removeAttribute("src"); try { video.load(); } catch (e) {}
}
video.addEventListener("playing", () => spinner.classList.add("hidden"));
video.addEventListener("waiting", () => spinner.classList.remove("hidden"));

// ---- series modal -----------------------------------------------------------
const modal = $("#seriesModal");
$("#seriesClose").addEventListener("click", () => modal.classList.remove("open"));
async function openSeries(s) {
  $("#seriesTitle").textContent = s.name;
  $("#seasonTabs").innerHTML = "";
  $("#episodes").innerHTML = "<div class='liststatus'>Loading episodes…</div>";
  modal.classList.add("open");
  try {
    const data = await getJSON("/api/series_info?id=" + s.id);
    const seasons = data.seasons || [];
    if (!seasons.length) { $("#episodes").innerHTML = "<div class='liststatus'>No episodes.</div>"; return; }
    seasons.forEach((se, i) => {
      const b = document.createElement("button");
      b.className = "cat" + (i === 0 ? " active" : "");
      b.textContent = "Season " + se.season;
      b.addEventListener("click", () => {
        document.querySelectorAll("#seasonTabs .cat").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        renderEpisodes(se, s.name);
      });
      $("#seasonTabs").appendChild(b);
    });
    renderEpisodes(seasons[0], s.name);
  } catch (e) {
    $("#episodes").innerHTML = "<div class='liststatus'>Couldn't load: " + esc(e.message) + "</div>";
  }
}
function renderEpisodes(se, name) {
  const wrap = $("#episodes");
  wrap.innerHTML = "";
  for (const ep of se.episodes) {
    const b = document.createElement("button");
    b.className = "chan";
    b.innerHTML = `<span class="logo ph">▶</span><span class="cname">${esc(ep.title || ("Episode " + ep.num))}</span>`;
    b.addEventListener("click", () => { modal.classList.remove("open"); playEpisode(ep, name); });
    wrap.appendChild(b);
  }
}

// ---- controls ---------------------------------------------------------------
$("#refreshBtn").addEventListener("click", async () => {
  for (const k of Object.keys(state)) state[k].loaded = false;
  if (tab === "live") await fetch("/api/live?refresh=1").catch(() => {});
  loadTab();
});
let searchT = null;
searchEl.addEventListener("input", () => { clearTimeout(searchT); searchT = setTimeout(renderContent, 150); });

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

// ---- boot -------------------------------------------------------------------
const last = recall("lastLabel");
if (last) nowName.textContent = last;
loadTab();
