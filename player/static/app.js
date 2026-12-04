"use strict";
/* =====================================================================
   Cloud TV client
   ===================================================================== */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 300));

const ICON = {
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.8v14.4a.8.8 0 0 0 1.2.7l11.6-7.2a.8.8 0 0 0 0-1.4L8.2 4.1A.8.8 0 0 0 7 4.8z"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7"/></svg>',
};

/* ---------------------------------------------------------------- state */
const S = {
  tab: null, profile: null, profiles: [],
  live: null, vod: { movies: null, shows: null },
  prog: {}, genre: "All", liveShown: [], playing: null, resume: 0,
};
let hls = null, saveTimer = null, heroTimer = null, idleTimer = null;

/* -------------------------------------------------------------- storage */
const LS = {
  get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* quota */ } },
};

/* ------------------------------------------------------------------ net */
const api = (path) => path + (path.includes("?") ? "&" : "?") + "p=" + encodeURIComponent(S.profile ? S.profile.id : "");
const img = (u, w) => u ? "/img?u=" + encodeURIComponent(u) + "&w=" + Math.min(1280, Math.round(w * Math.min(2, window.devicePixelRatio || 1))) : "";
async function getJSON(u) {
  const r = await fetch(u, { credentials: "same-origin" });
  if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  const d = await r.json();
  if (d && d.error) throw new Error(d.error);
  return d;
}
const post = (u, body) => fetch(api(u), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), keepalive: true }).catch(() => {});

/* Paint instantly from the last copy on this device, then refresh quietly. */
async function swr(url, paint) {
  const key = "c:" + url;
  const cached = LS.get(key);
  if (cached) paint(cached, true);
  try {
    const fresh = await getJSON(url);
    const s = JSON.stringify(fresh);
    if (!cached || JSON.stringify(cached) !== s) { LS.set(key, fresh); paint(fresh, false); }
  } catch (e) { if (!cached) throw e; }
}

const imgTag = (u, w, cls = "", alt = "") =>
  u ? `<img class="fade ${cls}" src="${esc(img(u, w))}" alt="${esc(alt)}" loading="lazy" decoding="async" onload="this.classList.add('in')" onerror="this.remove()">` : "";

const cleanTitle = (t) => String(t || "").replace(/^[^\p{L}\p{N}]+/u, "").replace("Continue Watching", "Continue watching").trim();

/* ============================================================ profiles */
async function initProfiles() {
  try { S.profiles = await getJSON("/api/profiles"); } catch (e) { S.profiles = []; }
  const saved = S.profiles.find((p) => p.id === LS.get("profileId"));
  saved ? setProfile(saved) : showPicker();
}
function setProfile(p) {
  S.profile = p;
  LS.set("profileId", p.id);
  document.cookie = "profile=" + encodeURIComponent(p.id) + ";path=/;max-age=31536000;samesite=lax";
  const av = $("#profileBtn");
  av.textContent = (p.name || "?").charAt(0).toUpperCase();
  av.style.background = p.color;
  av.setAttribute("aria-label", "Profile: " + p.name + ". Switch profile");
  $("#picker").hidden = true;
  document.body.classList.remove("locked");
  S.live = null; S.vod = { movies: null, shows: null };
  setTab(LS.get("tab") || "live", true);
  idle(prefetch);
}
let editing = false;
function showPicker() {
  const grid = $("#profileGrid");
  grid.innerHTML = "";
  for (const p of S.profiles) {
    const b = h("button", "profile");
    b.innerHTML = `<span class="pav" style="background:${esc(p.color)}">${esc((p.name || "?").charAt(0).toUpperCase())}</span>
      <span class="pnm">${esc(p.name)}</span>${p.kind === "kids" ? '<span class="kid-tag">Kids</span>' : ""}`;
    b.addEventListener("click", () => (editing ? renameProfile(p) : setProfile(p)));
    grid.appendChild(b);
  }
  $("#picker").classList.toggle("editing", editing);
  $("#editProfiles").textContent = editing ? "Done" : "Edit names";
  $("#picker").hidden = false;
  document.body.classList.add("locked");
}
async function renameProfile(p) {
  const name = prompt("Name for this profile", p.name);
  if (!name || !name.trim()) return;
  try {
    S.profiles = await (await fetch("/api/profiles", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: p.id, name: name.trim() }) })).json();
  } catch (e) {}
  if (S.profile && S.profile.id === p.id) { S.profile = S.profiles.find((x) => x.id === p.id); $("#profileBtn").textContent = S.profile.name.charAt(0).toUpperCase(); }
  showPicker();
}
$("#editProfiles").addEventListener("click", () => { editing = !editing; showPicker(); });
$("#profileBtn").addEventListener("click", () => { editing = false; showPicker(); });

/* ========================================================== Tesla mode */
function applyTesla(on) {
  document.body.classList.toggle("tesla", on);
  $("#teslaBtn").setAttribute("aria-pressed", on ? "true" : "false");
  LS.set("tesla", on);
  moveInk();
}
$("#teslaBtn").addEventListener("click", () => applyTesla(!document.body.classList.contains("tesla")));
applyTesla(LS.get("tesla") === true);

/* ================================================================ tabs */
$$(".tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
function moveInk() {
  const a = $(".tab.active"), ink = $(".tab-ink");
  if (!a || !ink) return;
  ink.style.width = a.offsetWidth + "px";
  ink.style.transform = `translateX(${a.offsetLeft}px)`;
}
window.addEventListener("resize", moveInk);

function setTab(t, force) {
  if (S.tab === t && !force) return;
  S.tab = t;
  LS.set("tab", t);
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
  moveInk();
  $("#search").value = "";
  $("#search").placeholder = t === "live" ? "Search channels" : t === "movies" ? "Search films" : "Search shows";
  $("#liveView").hidden = t !== "live";
  $("#vodView").hidden = t === "live";
  $("#results").hidden = true;
  $("#hero").hidden = false; $("#rails").hidden = false;
  $("#status").hidden = true;
  stopHero();
  window.scrollTo(0, 0);
  t === "live" ? loadLive() : loadVod(t);
}

window.addEventListener("scroll", () => {
  $("#topbar").classList.toggle("solid", window.scrollY > 24 || S.tab === "live");
}, { passive: true });

function showStatus(title, body) {
  const s = $("#status");
  s.innerHTML = `<strong>${esc(title)}</strong>${esc(body || "")}`;
  s.hidden = false;
}

/* =============================================================== LIVE */
const GENRES = ["Entertainment", "Movies", "Sports", "Kids", "News", "Documentaries", "Music"];
function genreOf(cat) {
  const c = (cat || "").toLowerCase();
  if (/kids|child|cartoon|disney|junior|\bfamily\b|nick|cbeebies|cbbc|boomerang/.test(c)) return "Kids";
  if (/sport|espn|sky sp|tnt sport|football|racing|ufc|wwe|boxing|\bf1\b|golf|cricket|rugby|premier/.test(c)) return "Sports";
  if (/movie|cinema|\bfilm/.test(c)) return "Movies";
  if (/news|cnbc|bloomberg/.test(c)) return "News";
  if (/document|docu|history|discovery|nat geo|geographic|science/.test(c)) return "Documentaries";
  if (/music|mtv|vevo|\bhits\b|radio|kerrang|\bkiss\b|magic/.test(c)) return "Music";
  return "Entertainment";
}

async function loadLive() {
  $("#topbar").classList.add("solid");
  if (S.live) { renderLive(); return; }
  $("#guide").innerHTML = Array.from({ length: 9 }, () => '<div class="sk-row"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>').join("");
  $("#genreRail").innerHTML = "";
  try {
    await swr(api("/api/live"), (d) => {
      S.live = d.map((c) => ({ ...c, g: genreOf(c.cat) }));
      if (S.tab === "live") renderLive();
    });
  } catch (e) {
    $("#guide").innerHTML = "";
    showStatus("Couldn’t load channels", "Your TV service didn’t answer. Check the box is online, then reopen the app.");
  }
}

function renderLive() {
  const q = $("#search").value.trim().toLowerCase();
  const list = q ? S.live.filter((c) => c.name.toLowerCase().includes(q)) : S.live;
  const counts = {};
  for (const c of list) counts[c.g] = (counts[c.g] || 0) + 1;

  const rail = $("#genreRail");
  rail.innerHTML = "";
  for (const g of ["All", ...GENRES]) {
    const n = g === "All" ? list.length : counts[g] || 0;
    if (g !== "All" && !n) continue;
    const b = h("button", "genre" + (S.genre === g ? " active" : ""),
      `<span>${g === "All" ? "All channels" : g}</span><span class="n">${n}</span>`);
    b.addEventListener("click", () => { S.genre = g; renderLive(); window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" }); });
    rail.appendChild(b);
  }

  const guide = $("#guide");
  guide.innerHTML = "";
  $("#status").hidden = true;
  const groups = S.genre === "All" ? GENRES : [S.genre];
  S.liveShown = [];
  const sections = [];
  for (const g of groups) {
    const items = list.filter((c) => c.g === g);
    if (!items.length) continue;
    S.liveShown.push(...items);
    sections.push([g, items]);
  }
  if (!sections.length) {
    showStatus(q ? `No channels match “${q}”` : "No channels here", q ? "Try a shorter search." : "");
    return;
  }
  // render in chunks so thousands of channels never block the screen
  const queue = [];
  for (const [g, items] of sections) {
    const sec = h("section", "guide-section");
    sec.innerHTML = `<h2>${g}</h2>`;
    guide.appendChild(sec);
    for (const c of items) queue.push([sec, c]);
  }
  let i = 0;
  const step = () => {
    const end = Math.min(queue.length, i + (i === 0 ? 60 : 220));
    const frag = new Map();
    for (; i < end; i++) {
      const [sec, c] = queue[i];
      if (!frag.has(sec)) frag.set(sec, document.createDocumentFragment());
      frag.get(sec).appendChild(chRow(c));
    }
    frag.forEach((f, sec) => sec.appendChild(f));
    if (i < queue.length) requestAnimationFrame(step);
  };
  step();
}

function initials(name) {
  return (name || "").replace(/\b(hd|fhd|uhd|4k|sd|uk|us)\b/gi, "").trim().split(/\s+/).slice(0, 2).map((w) => w.charAt(0)).join("").toUpperCase();
}
function chRow(c, compact) {
  const b = h("button", "ch" + (S.playing && S.playing.kind === "live" && S.playing.id === c.id ? " playing" : ""));
  b.dataset.id = c.id;
  b.innerHTML = `<span class="plate">${c.logo ? imgTag(c.logo, 120, "", c.name) : `<span class="initials">${esc(initials(c.name))}</span>`}</span>
    <span class="num">${c.num || ""}</span>
    <span class="info"><div class="name">${esc(c.name)}</div><div class="now"></div><div class="bar"><i></i></div></span>
    <span class="next"></span>`;
  b.addEventListener("click", () => playLive(c));
  watchEpg(b, c.id);
  return b;
}

/* ---- guide data: fetched only for channels that scroll into view ---- */
const epg = new Map();
const epgQueue = new Set();
let epgTimer = null;
const hhmm = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const io = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    const id = e.target.dataset.id;
    io.unobserve(e.target);
    const c = epg.get(id);
    if (c && Date.now() - c.at < 300000) fillEpg(e.target, c.list); else epgQueue.add(id);
  }
  flushEpg();
}, { rootMargin: "300px 0px" });
function watchEpg(row, id) { const c = epg.get(String(id)); if (c) fillEpg(row, c.list); io.observe(row); }
function flushEpg() {
  if (epgTimer || !epgQueue.size) return;
  epgTimer = setTimeout(async () => {
    epgTimer = null;
    const ids = [...epgQueue].slice(0, 40);
    ids.forEach((i) => epgQueue.delete(i));
    try {
      const d = await getJSON(api("/api/epg?ids=" + ids.join(",")));
      for (const id of ids) {
        const list = d[id] || [];
        epg.set(id, { list, at: Date.now() });
        $$(`.ch[data-id="${id}"]`).forEach((r) => fillEpg(r, list));
      }
    } catch (e) {}
    flushEpg();
  }, 180);
}
function nowNext(list) {
  const t = Date.now() / 1000;
  const cur = list.find((p) => p.start <= t && p.end > t) || null;
  const nxt = list.find((p) => p.start >= (cur ? cur.end - 60 : t)) || null;
  return { cur, nxt: nxt === cur ? null : nxt };
}
function fillEpg(row, list) {
  const { cur, nxt } = nowNext(list || []);
  const now = $(".now", row), bar = $(".bar i", row), next = $(".next", row);
  if (cur && cur.title) {
    now.textContent = cur.title;
    const pct = Math.max(0, Math.min(100, ((Date.now() / 1000 - cur.start) / (cur.end - cur.start)) * 100));
    if (bar) bar.style.width = pct + "%";
  }
  if (next && nxt && nxt.title) next.innerHTML = `<b>${hhmm(nxt.start)}</b>${esc(nxt.title)}`;
}

/* ===================================================== MOVIES / SHOWS */
async function loadVod(kind) {
  $("#topbar").classList.toggle("solid", window.scrollY > 24);
  $("#status").hidden = true;
  const st = S.vod[kind];
  if (st) { renderVod(kind, st); return; }
  vodSkeleton();
  let base = null, reco = [];
  const paint = () => {
    if (!base) return;
    S.vod[kind] = [...reco, ...base];
    if (S.tab === kind && $("#results").hidden) renderVod(kind, S.vod[kind]);
  };
  try {
    await Promise.all([
      refreshProgress(),
      swr(api(kind === "movies" ? "/api/vod_rails" : "/api/series_rails"), (d) => { base = d; paint(); }),
      swr(api("/api/reco?type=" + kind), (d) => { reco = d || []; paint(); }).catch(() => {}),
    ]);
  } catch (e) {
    $("#hero").innerHTML = ""; $("#rails").innerHTML = "";
    showStatus("Couldn’t load " + (kind === "movies" ? "films" : "shows"), "Your TV service didn’t answer. Check the box is online, then reopen the app.");
  }
}
async function refreshProgress() { try { S.prog = await getJSON(api("/api/progress_all")); } catch (e) {} }

function vodSkeleton() {
  $("#hero").innerHTML = '<div class="hero-sk"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>';
  $("#rails").innerHTML = Array.from({ length: 3 }, () =>
    `<section class="rail"><div class="sk sk-head"></div><div class="strip">${'<div class="sk sk-poster"></div>'.repeat(9)}</div></section>`).join("");
}

function renderVod(kind, rails) {
  renderHero(kind, rails);
  const box = $("#rails");
  box.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const r of rails) {
    if (!r.items || !r.items.length) continue;
    const sec = h("section", "rail");
    sec.innerHTML = `<h2>${esc(cleanTitle(r.title))}</h2>`;
    const strip = h("div", "strip");
    for (const it of r.items) strip.appendChild(poster(it));
    sec.appendChild(strip);
    frag.appendChild(sec);
  }
  box.appendChild(frag);
}

function progKey(it) { return (it.series ? "series:" : "movie:") + it.id; }
function poster(it) {
  const b = h("button", "poster");
  const pr = S.prog[progKey(it)];
  let extra = "";
  if (pr && pr.done) extra = `<span class="seen" aria-label="Watched">${ICON.check}</span>`;
  else if (pr && pr.dur && pr.pos > 30) extra = `<span class="pbar"><i style="width:${Math.min(100, (pr.pos / pr.dur) * 100).toFixed(1)}%"></i></span>`;
  b.innerHTML = `<span class="poster-art"><span class="poster-ph">${esc(it.name)}</span>${imgTag(it.logo, 220, "", it.name)}${extra}</span>
    <span class="poster-name">${esc(it.name)}</span>`;
  b.addEventListener("click", () => (it.resume ? playResume(it) : openSheet(it)));
  return b;
}

/* ---------------------------------------------------------------- hero */
function stopHero() { clearInterval(heroTimer); heroTimer = null; }
function renderHero(kind, rails) {
  stopHero();
  const hero = $("#hero");
  const pick = (re) => rails.find((r) => re.test(cleanTitle(r.title)));
  const src = pick(/^Recommended/) || pick(/^New/) || rails.find((r) => r.items && r.items.length) || { items: [] };
  const feats = src.items.filter((i) => i.logo).slice(0, 5);
  if (!feats.length) { hero.innerHTML = ""; hero.style.height = "calc(var(--top) + 30px)"; return; }
  hero.style.height = "";
  hero.innerHTML = `<div class="hero-art"></div><div class="hero-shade"></div>
    <div class="hero-copy"><h1 class="hero-title"></h1><div class="meta"></div><p class="hero-plot"></p>
      <div class="hero-actions">
        <button class="btn-primary" data-act="play">${ICON.play}<span>Play</span></button>
        <button class="btn-ghost" data-act="info">${ICON.info}<span>More info</span></button>
      </div></div>
    <div class="hero-dots" role="tablist"></div>`;
  const art = $(".hero-art", hero), dots = $(".hero-dots", hero);
  feats.forEach((it, i) => {
    const layer = h("div", "hero-layer");
    layer.innerHTML = `<img class="hero-ambient" src="${esc(img(it.logo, 200))}" alt="" decoding="async">
                       <img class="hero-poster fade" src="${esc(img(it.logo, 420))}" alt="" decoding="async" onload="this.classList.add('in')">`;
    art.appendChild(layer);
    const d = h("button");
    d.setAttribute("aria-label", it.name);
    d.addEventListener("click", () => { show(i); restart(); });
    dots.appendChild(d);
  });
  if (feats.length < 2) dots.hidden = true;
  let cur = -1;
  const copy = $(".hero-copy", hero);
  const show = (i) => {
    if (i === cur) return;
    cur = i;
    const it = feats[i];
    $$(".hero-layer", art).forEach((l, n) => l.classList.toggle("on", n === i));
    $$("button", dots).forEach((d, n) => d.classList.toggle("on", n === i));
    copy.classList.add("swap");
    const dp = getDetails(it);
    heroBackdrop(dp, $$(".hero-layer", art)[i]);
    setTimeout(() => {
      if (cur !== i) return;
      $(".hero-title", copy).textContent = it.name;
      $(".meta", copy).innerHTML = metaHTML({ rating: it.rating, cat: it.cat });
      $(".hero-plot", copy).textContent = it.plot || "";
      const pr = S.prog[progKey(it)];
      $('[data-act="play"] span', copy).textContent = pr && !pr.done && pr.pos > 30 ? "Resume" : "Play";
      copy.classList.remove("swap");
      dp.then((d) => {
        if (cur !== i) return;
        $(".meta", copy).innerHTML = metaHTML({ ...d, rating: d.rating || it.rating, cat: it.cat });
        if (d.plot && !it.plot) $(".hero-plot", copy).textContent = d.plot;
      });
    }, reduceMotion ? 0 : 220);
  };
  $('[data-act="play"]', copy).onclick = () => { const it = feats[cur]; it.series ? openSheet(it) : playMovie(it, true); };
  $('[data-act="info"]', copy).onclick = () => openSheet(feats[cur]);
  const restart = () => {
    stopHero();
    if (!reduceMotion && feats.length > 1) heroTimer = setInterval(() => show((cur + 1) % feats.length), 9000);
  };
  hero.onpointerenter = stopHero;
  hero.onpointerleave = restart;
  show(0);
  restart();
}
const details = new Map();
async function getDetails(it) {
  const k = progKey(it);
  if (details.has(k)) return details.get(k);
  const p = (it.series ? getJSON(api("/api/series_info?id=" + it.id)).then((d) => ({ ...d.meta, seasons: d.seasons }))
                       : getJSON(api("/api/vod_info?id=" + it.id))).catch(() => ({}));
  details.set(k, p);
  return p;
}
async function heroBackdrop(dp, layer) {
  const d = await dp;
  if (!d.backdrop || !layer || $(".hero-backdrop", layer)) return;
  const bd = h("img", "hero-backdrop fade");
  bd.decoding = "async"; bd.alt = "";
  bd.onload = () => { bd.classList.add("in"); const p = $(".hero-poster", layer); if (p) p.remove(); };
  bd.src = img(d.backdrop, 1280);
  layer.insertBefore(bd, layer.children[1]);
}
/* "EN| KIDS & FAMILY" -> "Kids & Family"; drop non-genre buckets like "New releases" */
function niceCat(c) {
  c = String(c || "").replace(/^[A-Z]{2,3}\s*[|:-]\s*/i, "").trim();
  if (!c || /new|release|latest|recent|vip|\b4k\b|\bhd\b|top\s*\d|popular/i.test(c)) return "";
  if (c === c.toUpperCase()) c = c.toLowerCase().replace(/\b\p{L}/gu, (m) => m.toUpperCase());
  return c;
}
function metaHTML(d) {
  const out = [];
  if (d.year) out.push(`<span>${esc(d.year)}</span>`);
  const r = parseFloat(d.rating);
  if (r && r > 0) out.push(`<span class="rating">${r.toFixed(1)}</span>`);
  if (d.duration) out.push(`<span>${esc(fmtDur(d.duration))}</span>`);
  const genre = d.genre || niceCat(d.cat);
  if (genre) out.push(`<span>${esc(genre.split(/[,/]/).slice(0, 2).map((s) => s.trim()).join(", "))}</span>`);
  return out.join("");
}
function fmtDur(s) {
  const m = String(s).match(/(\d+):(\d+)/);
  if (m) { const hh = +m[1], mm = +m[2]; return hh ? `${hh} h ${mm} min` : `${mm} min`; }
  return s;
}

/* ---------------------------------------------------------------- sheet */
let sheetItem = null;
async function openSheet(it) {
  sheetItem = it;
  const sh = $("#sheet");
  $("#sheetTitle").textContent = it.name;
  $("#sheetMeta").innerHTML = metaHTML({ rating: it.rating, cat: it.cat });
  $("#sheetPlot").textContent = it.plot || "";
  $("#sheetCast").textContent = "";
  $("#sheetSeasons").innerHTML = ""; $("#sheetEpisodes").innerHTML = "";
  const amb = $("#sheetAmbient"), bd = $("#sheetBackdrop");
  amb.src = it.logo ? img(it.logo, 200) : ""; amb.hidden = !it.logo;
  bd.hidden = true; bd.removeAttribute("src");
  setPlayButton(it, null);
  sh.hidden = false;
  document.body.classList.add("locked");
  pushView("sheet");
  sh.scrollTop = 0;
  $("#sheetPlay").focus({ preventScroll: true });

  const d = await getDetails(it);
  if (sheetItem !== it) return;
  if (d.backdrop) { bd.onload = () => (bd.hidden = false); bd.src = img(d.backdrop, 1280); }
  $("#sheetMeta").innerHTML = metaHTML({ ...d, rating: d.rating || it.rating, cat: it.cat });
  if (d.plot) $("#sheetPlot").textContent = d.plot;
  if (d.cast) $("#sheetCast").textContent = "Starring " + d.cast.split(",").slice(0, 5).map((s) => s.trim()).join(", ");
  if (it.series) renderSeasons(it, d.seasons || []);
  setPlayButton(it, d);
}
function setPlayButton(it, d) {
  const btn = $("#sheetPlay");
  const pr = S.prog[progKey(it)];
  let label = "Play", action = () => playMovie(it, false);
  if (it.series) {
    const seasons = (d && d.seasons) || [];
    const first = seasons[0] && seasons[0].episodes[0];
    if (pr && pr.ep_id) {
      label = pr.done ? "Watch next episode" : "Resume " + epLabel(pr.season, pr.ep_num);
      action = () => {
        if (pr.done) { const n = nextEpisode(seasons, pr.ep_id); if (n) return playEpisode(it, n.se, n.ep, 0); }
        playEpisode(it, { season: pr.season }, { id: pr.ep_id, title: pr.ep_name, num: pr.ep_num }, pr.pos || 0);
      };
    } else if (first) {
      label = "Play " + epLabel(seasons[0].season, first.num);
      action = () => playEpisode(it, seasons[0], first, 0);
    } else { label = "Loading episodes"; action = () => {}; }
  } else if (pr && !pr.done && pr.pos > 30) {
    label = "Resume";
    if (pr.dur) label += ` (${Math.max(1, Math.round((pr.dur - pr.pos) / 60))} min left)`;
    action = () => playMovie(it, true);
  } else if (pr && pr.done) { label = "Play again"; }
  btn.innerHTML = ICON.play + `<span>${esc(label)}</span>`;
  btn.onclick = action;
}
const epLabel = (s, e) => (s ? "S" + s : "") + (e ? " E" + e : "");
function nextEpisode(seasons, epId) {
  const flat = [];
  for (const se of seasons) for (const ep of se.episodes) flat.push({ se, ep });
  const i = flat.findIndex((x) => String(x.ep.id) === String(epId));
  return i >= 0 ? flat[i + 1] : null;
}
function renderSeasons(it, seasons) {
  const tabs = $("#sheetSeasons"), list = $("#sheetEpisodes");
  const pr = S.prog[progKey(it)];
  const start = Math.max(0, seasons.findIndex((s) => pr && String(s.season) === String(pr.season)));
  const draw = (idx) => {
    $$("button", tabs).forEach((b, n) => b.classList.toggle("on", n === idx));
    list.innerHTML = "";
    const se = seasons[idx];
    for (const ep of se.episodes) {
      const li = h("li");
      const isCur = pr && String(pr.ep_id) === String(ep.id);
      const b = h("button", "ep", `<span class="en">${ep.num ?? ""}</span><span class="et">${esc(ep.title || "Episode " + ep.num)}</span>${isCur ? `<span class="tag">${pr.done ? "Watched" : "Continue"}</span>` : ""}`);
      b.addEventListener("click", () => playEpisode(it, se, ep, isCur && !pr.done ? pr.pos : 0));
      li.appendChild(b); list.appendChild(li);
    }
  };
  if (seasons.length > 1) seasons.forEach((se, i) => { const b = h("button", "", "Season " + esc(se.season)); b.onclick = () => draw(i); tabs.appendChild(b); });
  if (seasons.length) draw(start);
}
function closeSheet() { $("#sheet").hidden = true; sheetItem = null; if ($("#player").hidden && $("#picker").hidden) document.body.classList.remove("locked"); }
$$("#sheet [data-close]").forEach((e) => e.addEventListener("click", () => history.back()));

/* ============================================================= player */
function playLive(c) { startPlaying({ kind: "live", id: c.id, name: c.name, cat: c.cat, num: c.num, logo: c.logo }, 0); }
function playMovie(it, resume) {
  const pr = S.prog[progKey(it)];
  startPlaying({ kind: "movie", id: it.id, name: it.name, cat: it.cat || "", logo: it.logo }, resume && pr && !pr.done ? pr.pos : 0);
}
function playEpisode(it, se, ep, pos) {
  startPlaying({ kind: "series", id: it.id, name: it.name, cat: it.cat || "", logo: it.logo,
                 ep_id: ep.id, ep_name: ep.title || "", ep_num: ep.num, season: se && se.season }, pos || 0);
}
function playResume(it) {
  const r = it.resume;
  if (r.kind === "episode") {
    const pr = S.prog[progKey(it)] || {};
    startPlaying({ kind: "series", id: it.id, name: it.name, cat: it.cat, logo: it.logo, ep_id: r.playId,
                   ep_name: pr.ep_name || "", ep_num: pr.ep_num, season: pr.season }, r.pos || 0);
  } else {
    startPlaying({ kind: "movie", id: it.id, name: it.name, cat: it.cat, logo: it.logo }, r.pos || 0);
  }
}

function startPlaying(m, pos) {
  const P = $("#player");
  const wasOpen = !P.hidden;
  if (wasOpen) saveProgress();
  S.playing = m; S.resume = pos || 0;
  const live = m.kind === "live";
  P.classList.toggle("is-live", live);
  $("#nowName").textContent = live ? (m.num ? m.num + "  " : "") + m.name : m.name;
  $("#nowSub").textContent = live ? "" : m.kind === "series" ? [epLabel(m.season, m.ep_num), m.ep_name].filter(Boolean).join("  ") : "";
  if (live) { const c = epg.get(String(m.id)); if (c) { const { cur } = nowNext(c.list); if (cur) $("#nowSub").textContent = "Now: " + cur.title; } }
  $("#playerError").hidden = true;
  $$(".ch.playing").forEach((e) => e.classList.remove("playing"));
  if (live) $$(`.ch[data-id="${m.id}"]`).forEach((e) => e.classList.add("playing"));
  if (!wasOpen) { P.hidden = false; document.body.classList.add("locked"); pushView("player"); }
  wake();
  post("/api/watch", { type: m.kind, id: m.id, name: m.name, cat: m.cat });
  const url = live ? `/play/${m.id}.m3u8` : m.kind === "movie" ? `/movie/${m.id}` : `/episode/${m.ep_id}`;
  load(url, live);
  if (P.classList.contains("guide-open")) drawMiniGuide();
}

function load(url, isHls) {
  teardown(false);
  const v = $("#video");
  $("#spinner").hidden = false;
  const onMeta = () => {
    if (S.resume > 30 && (!v.duration || S.resume < v.duration * 0.95)) { try { v.currentTime = S.resume; } catch (e) {} }
    v.play().catch(() => {});
  };
  if (isHls && v.canPlayType("application/vnd.apple.mpegurl")) {
    v.src = url; v.addEventListener("loadedmetadata", onMeta, { once: true });     // Safari/iPad: native (plays HEVC)
  } else if (isHls && window.Hls && Hls.isSupported()) {
    hls = new Hls({ maxBufferLength: 30, backBufferLength: 30, manifestLoadingMaxRetry: 4, fragLoadingMaxRetry: 6, levelLoadingMaxRetry: 6 });
    hls.on(Hls.Events.BUFFER_CODECS, (e, d) => {
      const vc = d.video && (d.video.codec || "");
      if (/^(hvc1|hev1)/.test(vc) && !(window.MediaSource && MediaSource.isTypeSupported(`video/mp4; codecs="${vc}"`))) {
        playerError("This channel's picture can’t show in this browser", "It uses HEVC video, which this browser doesn’t decode. It plays on the iPad.");
      }
    });
    hls.on(Hls.Events.MANIFEST_PARSED, () => v.play().catch(() => {}));
    hls.on(Hls.Events.ERROR, (e, d) => {
      if (!d.fatal) return;
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR && (d.details || "").indexOf("manifest") > -1) return playerError("This channel isn’t on right now", "Try another channel, or come back in a few minutes.");
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR) hls.startLoad();
      else if (d.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
      else playerError("Playback stopped", "Try again, or pick something else.");
    });
    hls.loadSource(url); hls.attachMedia(v);
  } else {
    v.src = url; v.addEventListener("loadedmetadata", onMeta, { once: true });
  }
  clearInterval(saveTimer);
  saveTimer = setInterval(saveProgress, 10000);
}
function teardown(save = true) {
  clearInterval(saveTimer);
  if (save) saveProgress();
  if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
  const v = $("#video");
  v.pause(); v.removeAttribute("src"); try { v.load(); } catch (e) {}
}
function saveProgress() {
  const m = S.playing, v = $("#video");
  if (!m || m.kind === "live" || !v.duration || !isFinite(v.duration) || v.currentTime < 5) return;
  const body = { kind: m.kind, id: m.id, name: m.name, cat: m.cat, logo: m.logo || "", pos: v.currentTime, dur: v.duration };
  if (m.kind === "series") Object.assign(body, { ep_id: m.ep_id, ep_name: m.ep_name, ep_num: m.ep_num, season: m.season });
  const key = (m.kind === "series" ? "series:" : "movie:") + m.id;
  S.prog[key] = { ...(S.prog[key] || {}), ...body, done: body.pos / body.dur > 0.93 };
  post("/api/progress", body);
}
function playerError(title, body) {
  const box = $("#playerError");
  const live = S.playing && S.playing.kind === "live";
  box.innerHTML = `<strong>${esc(title)}</strong><p>${esc(body)}</p><div class="row">
    ${live ? '<button class="btn-ghost" data-e="next">Next channel</button>' : ""}
    <button class="btn-primary" data-e="back"><span>Back</span></button></div>`;
  box.hidden = false; $("#spinner").hidden = true;
  $('[data-e="back"]', box).onclick = () => history.back();
  const n = $('[data-e="next"]', box); if (n) n.onclick = () => zap(1);
}
function closePlayer() {
  teardown(true);
  const P = $("#player");
  P.hidden = true; P.classList.remove("guide-open", "idle");
  S.playing = null;
  $$(".ch.playing").forEach((e) => e.classList.remove("playing"));
  if ($("#sheet").hidden && $("#picker").hidden) document.body.classList.remove("locked");
  // pick up new progress so ticks / bars / Continue watching are current
  if (S.tab !== "live") { S.vod[S.tab] = null; refreshProgress().then(() => loadVod(S.tab)); }
  else refreshProgress();
}
const vid = $("#video");
vid.addEventListener("playing", () => { $("#spinner").hidden = true; });
vid.addEventListener("waiting", () => { $("#spinner").hidden = false; });
vid.addEventListener("pause", saveProgress);
vid.addEventListener("ended", () => {
  saveProgress();
  const m = S.playing;
  if (m && m.kind === "series") {         // roll straight into the next episode
    getDetails({ id: m.id, series: true }).then((d) => {
      const n = nextEpisode(d.seasons || [], m.ep_id);
      if (n && S.playing === m) playEpisode({ id: m.id, name: m.name, cat: m.cat, logo: m.logo }, n.se, n.ep, 0);
    });
  }
});
vid.addEventListener("error", () => {
  if (hls || !S.playing) return;
  if (S.playing.kind === "live") playerError("This channel isn’t on right now", "Try another channel, or come back in a few minutes.");
  else playerError("This won’t play right now", "The file may be unavailable, or in a format this device can’t play.");
});

/* chrome: hides itself while watching, wakes on any touch */
function wake() {
  const P = $("#player");
  P.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => { if (!P.classList.contains("guide-open") && !vid.paused) P.classList.add("idle"); }, 3200);
}
["pointermove", "pointerdown", "keydown"].forEach((ev) => $("#player").addEventListener(ev, wake, { passive: true }));
$("#backBtn").addEventListener("click", () => history.back());

/* channel up / down and the in-player guide */
function zap(dir) {
  const list = S.liveShown.length ? S.liveShown : S.live || [];
  if (!S.playing || S.playing.kind !== "live" || !list.length) return;
  let i = list.findIndex((c) => c.id === S.playing.id);
  i = (i + dir + list.length) % list.length;
  playLive(list[i]);
}
$("#chUp").addEventListener("click", () => zap(-1));
$("#chDown").addEventListener("click", () => zap(1));
$("#guideBtn").addEventListener("click", () => {
  const P = $("#player");
  P.classList.toggle("guide-open");
  if (P.classList.contains("guide-open")) drawMiniGuide();
  wake();
});
function drawMiniGuide() {
  const g = $("#miniGuide");
  const list = (S.liveShown.length ? S.liveShown : S.live || []).slice(0, 400);
  g.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const c of list) frag.appendChild(chRow(c, true));
  g.appendChild(frag);
  const cur = $(".ch.playing", g);
  if (cur) cur.scrollIntoView({ block: "center" });
}

/* ============================================================== search */
let searchT = null;
$("#search").addEventListener("input", () => { clearTimeout(searchT); searchT = setTimeout(runSearch, 220); });
async function runSearch() {
  const q = $("#search").value.trim();
  if (S.tab === "live") { if (S.live) renderLive(); return; }
  const res = $("#results");
  if (q.length < 2) { res.hidden = true; $("#hero").hidden = false; $("#rails").hidden = false; $("#status").hidden = true; return; }
  try {
    const items = await getJSON(api((S.tab === "movies" ? "/api/vod?q=" : "/api/series?q=") + encodeURIComponent(q)));
    if ($("#search").value.trim() !== q) return;
    stopHero();
    $("#hero").hidden = true; $("#rails").hidden = true; res.hidden = false;
    $("#topbar").classList.add("solid");
    if (!items.length) {
      res.innerHTML = "";
      showStatus(`Nothing matches “${q}”`, "Check the spelling, or try fewer words.");
      return;
    }
    $("#status").hidden = true;
    res.innerHTML = `<h2>Results for “${esc(q)}”</h2>`;
    const grid = h("div", "grid");
    for (const it of items) grid.appendChild(poster(it));
    res.appendChild(grid);
  } catch (e) { showStatus("Search didn’t work", "Your TV service didn’t answer. Try again in a moment."); }
}

/* ============================================ history: back = close view */
function pushView(name) { history.pushState({ v: name }, ""); }
window.addEventListener("popstate", () => {
  if (!$("#player").hidden) return closePlayer();
  if (!$("#sheet").hidden) return closeSheet();
});
document.addEventListener("keydown", (e) => {
  const typing = e.target.matches && e.target.matches("input, textarea");
  if (e.key === "Escape" && (!$("#player").hidden || !$("#sheet").hidden)) { e.preventDefault(); history.back(); }
  if (!$("#player").hidden && S.playing && S.playing.kind === "live" && !typing) {
    if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "ChannelUp") { e.preventDefault(); zap(-1); }
    if (e.key === "ArrowDown" || e.key === "PageDown" || e.key === "ChannelDown") { e.preventDefault(); zap(1); }
  }
  if (e.key === "/" && !typing && $("#player").hidden) { e.preventDefault(); $("#search").focus(); }
});

/* ===================================== warm the other tabs in the background */
function prefetch() {
  const urls = [api("/api/live"), api("/api/vod_rails"), api("/api/series_rails")];
  urls.forEach((u, i) => setTimeout(() => swr(u, () => {}).catch(() => {}), 1500 + i * 1500));
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
initProfiles();
