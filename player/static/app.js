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

/* Apple devices (Safari/WebKit) get their own built-in HLS player: mature, and it decodes
   HEVC. Everywhere else hls.js, which is solid on growing playlists, where Chrome's
   newer built-in HLS can fail to parse segments. */
// A random id for this device, so stopping or starting something here never
// cuts off a film someone is watching on another device.
if (!/(^|;\s*)ctdev=/.test(document.cookie)) {
  document.cookie = `ctdev=${Math.random().toString(36).slice(2)}${Date.now().toString(36)}; max-age=31536000; path=/; samesite=lax${location.protocol === "https:" ? "; secure" : ""}`;
}
const NATIVE_HLS = /Apple/.test(navigator.vendor || "") &&
                   !!document.createElement("video").canPlayType("application/vnd.apple.mpegurl");

/* Can this device decode HEVC (and Dolby audio)? Safari on iPad: yes. Tesla: usually not. */
const HEVC_OK = (() => {
  const v = document.createElement("video");
  const t = 'video/mp4; codecs="hvc1.1.6.L120.90"';
  return !!(v.canPlayType(t) || (window.MediaSource && MediaSource.isTypeSupported && MediaSource.isTypeSupported(t)));
})();

/* ---------------------------------------------------------------- state */
const S = {
  tab: null, profile: null, profiles: [],
  live: null, vod: { movies: null, shows: null },
  prog: {}, favs: {}, hidden: {}, genre: "All", liveShown: [],
  playing: null, resume: 0, offset: 0, total: 0,
  liveMode: "list",
};
let hls = null, saveTimer = null, heroTimer = null, idleTimer = null, stallTimer = null, toastTimer = null;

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
  const d = await r.json().catch(() => ({}));
  if (!r.ok || (d && d.error)) { const e = new Error((d && d.error) || "HTTP " + r.status); e.reason = d && d.reason; throw e; }
  return d;
}
const post = (u, body) => fetch(api(u), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), keepalive: true }).catch(() => {});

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

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 2600);
}

/* ============================================================ profiles */
const LOCK_SVG = '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
async function initProfiles() {
  try { S.profiles = await getJSON("/api/profiles"); } catch (e) { S.profiles = []; }
  const saved = S.profiles.find((p) => p.id === LS.get("profileId"));
  saved && saved.open ? setProfile(saved) : showPicker();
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
  S.live = null; S.vod = { movies: null, shows: null }; S.favs = {}; S.hidden = {};
  loadFavs();
  getJSON(api("/api/hidden")).then((h) => { S.hidden = h || {}; }).catch(() => {});
  setTab(LS.get("tab") || "live", true);
  checkBedtime();
  checkRenewal();
  idle(prefetch);
}
let editing = false;
function showPicker() {
  $("#bedtime").hidden = true;
  const grid = $("#profileGrid");
  grid.innerHTML = "";
  for (const p of S.profiles) {
    const b = h("button", "profile");
    b.innerHTML = `<span class="pav" style="background:${esc(p.color)}">${esc((p.name || "?").charAt(0).toUpperCase())}${p.locked ? `<span class="lock" aria-label="PIN locked">${LOCK_SVG}</span>` : ""}</span>
      <span class="pnm">${esc(p.name)}</span>${p.kind === "kids" ? '<span class="kid-tag">Kids</span>' : ""}`;
    b.addEventListener("click", () => (editing ? editProfile(p) : chooseProfile(p)));
    grid.appendChild(b);
  }
  $("#picker").classList.toggle("editing", editing);
  $("#editProfiles").textContent = editing ? "Done" : "Edit profiles";
  $("#picker").hidden = false;
  document.body.classList.add("locked");
}
async function chooseProfile(p) {
  try { await fetch("/api/lock", { method: "POST" }); } catch (e) {}    // switching profile locks the grown-ups again
  if (p.locked && !(await askPin(p.id, `Enter ${p.name}’s PIN`))) return;
  try { S.profiles = await getJSON("/api/profiles"); } catch (e) {}
  setProfile(S.profiles.find((x) => x.id === p.id) || p);
}
const parentLocked = () => S.profiles.some((p) => p.kind !== "kids" && p.locked) &&
                           !S.profiles.some((p) => p.kind !== "kids" && p.locked && p.open);
$("#editProfiles").addEventListener("click", async () => {
  if (!editing && parentLocked() && !(await askPin("*", "Enter a grown-up’s PIN"))) return;
  try { S.profiles = await getJSON("/api/profiles"); } catch (e) {}
  editing = !editing; showPicker();
});
$("#profileBtn").addEventListener("click", () => { editing = false; showPicker(); });
$("#btSwitch").addEventListener("click", () => { editing = false; showPicker(); });

/* 4-digit PIN pad. id "*" accepts any grown-up's PIN. Resolves true when unlocked. */
function askPin(id, title) {
  return new Promise((resolve) => {
    const pad = $("#pinPad"), dots = $$(".pin-dots i", pad), err = $("#pinErr");
    let pin = "";
    $("#pinTitle").textContent = title;
    err.textContent = "";
    const draw = () => dots.forEach((d, i) => d.classList.toggle("on", i < pin.length));
    const done = (ok) => { pad.hidden = true; document.removeEventListener("keydown", onKey, true); resolve(ok); };
    const press = async (k) => {
      if (k === "cancel") return done(false);
      if (k === "del") { pin = pin.slice(0, -1); return draw(); }
      if (!/^\d$/.test(k) || pin.length >= 4) return;
      pin += k; draw();
      if (pin.length < 4) return;
      try {
        const r = await fetch("/api/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, pin }) });
        const d = await r.json().catch(() => ({}));
        if (r.ok && d.ok) return done(true);
        err.textContent = d.error || "That PIN isn’t right.";
      } catch (e) { err.textContent = "Couldn’t check the PIN. Try again."; }
      const box = $(".pin-dots", pad);
      box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
      pin = ""; setTimeout(draw, 250);
    };
    const onKey = (e) => {
      if (/^\d$/.test(e.key)) { e.preventDefault(); press(e.key); }
      else if (e.key === "Backspace") { e.preventDefault(); press("del"); }
      else if (e.key === "Escape") { e.preventDefault(); press("cancel"); }
    };
    $$(".pin-keys button", pad).forEach((b) => { b.onclick = () => press(b.dataset.k || b.textContent.trim()); });
    document.addEventListener("keydown", onKey, true);
    pin = ""; draw(); pad.hidden = false;
  });
}

/* profile settings: name, PIN (grown-ups), bedtime (kids) */
function editProfile(p) {
  const box = $("#profEdit"), kids = p.kind === "kids";
  $("#peTitle").textContent = kids ? "Kids profile" : "Profile";
  $("#peName").value = p.name;
  $("#pePinRow").hidden = kids;
  $("#peBedRow").hidden = !kids;
  $("#pePin").value = "";
  $("#pePin").placeholder = p.locked ? "New PIN (4 numbers)" : "4 numbers";
  $("#pePinHint").textContent = p.locked ? "PIN is on. Type a new one to change it." : "Kids will need this PIN to open this profile.";
  $("#pePinOff").hidden = !p.locked;
  $("#peBed").value = p.bedtime || "";
  $("#peErr").textContent = "";
  const save = async (extra) => {
    const body = { id: p.id, name: $("#peName").value.trim() || p.name, ...extra };
    if (kids) body.bedtime = $("#peBed").value;
    const pin = $("#pePin").value.trim();
    if (!kids && pin && extra.pin === undefined) {
      if (!/^\d{4}$/.test(pin)) { $("#peErr").textContent = "A PIN is 4 numbers."; return; }
      body.pin = pin;
    }
    try {
      const r = await fetch("/api/profiles", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const d = await r.json();
      if (!r.ok) { $("#peErr").textContent = d.error || "Couldn’t save."; return; }
      S.profiles = d;
      if (S.profile && S.profile.id === p.id) S.profile = d.find((x) => x.id === p.id);
      box.hidden = true; showPicker();
    } catch (e) { $("#peErr").textContent = "Couldn’t save. Try again."; }
  };
  $("#peForm").onsubmit = (e) => { e.preventDefault(); save({}); };
  $("#pePinOff").onclick = () => save({ pin: "" });
  $("#peCancel").onclick = () => { box.hidden = true; };
  box.hidden = false;
  setTimeout(() => $("#peName").focus(), 50);
}

/* bedtime: a kids profile rests from its bedtime until 6:30 */
function bedtimeNow(p) {
  if (!p || p.kind !== "kids" || !p.bedtime) return false;
  const [hh, mm] = p.bedtime.split(":").map(Number);
  const d = new Date(), now = d.getHours() * 60 + d.getMinutes(), bt = hh * 60 + mm, wake = 6 * 60 + 30;
  return bt > wake ? (now >= bt || now < wake) : (now >= bt && now < wake);
}
function checkBedtime() {
  const on = bedtimeNow(S.profile) && $("#picker").hidden;
  $("#bedtime").hidden = !on;
  if (!on) return false;
  $("#btText").textContent = `Cloud TV is resting until 6:30 in the morning. Sleep well, ${S.profile.name}.`;
  if (!$("#player").hidden) leavePlayer();
  return true;
}
setInterval(checkBedtime, 60000);

/* a gentle reminder before the TV subscription runs out */
async function checkRenewal() {
  let a = {};
  try { a = await getJSON("/api/account"); } catch (e) { return; }
  const exp = parseInt(a.exp, 10);
  const b = $("#banner");
  if (!exp) { b.hidden = true; return; }
  const days = (exp * 1000 - Date.now()) / 864e5;
  const when = new Date(exp * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
  if (days > 21 || LS.get("bannerOff") === new Date().toDateString()) { b.hidden = true; return; }
  b.innerHTML = `<span>${days < 0 ? `Your TV subscription ended on ${esc(when)}. Renew it with your provider to keep watching.`
                                    : `Your TV subscription ends on ${esc(when)}. Renew it with your provider to keep watching.`}</span>
                 <button type="button">Not now</button>`;
  $("button", b).onclick = () => { LS.set("bannerOff", new Date().toDateString()); b.hidden = true; };
  b.hidden = false;
}

/* ========================================================== favourites */
async function loadFavs() {
  try { S.favs = await getJSON(api("/api/favs")); } catch (e) { S.favs = {}; }
  if (S.tab === "live" && S.live) renderLive();
}
const isFav = (kind, id) => !!S.favs[kind + ":" + id];
async function toggleFav(kind, it) {
  const on = !isFav(kind, it.id);
  if (on) S.favs[kind + ":" + it.id] = { kind, id: it.id, name: it.name };
  else delete S.favs[kind + ":" + it.id];
  try {
    S.favs = await (await fetch(api("/api/favs"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, id: it.id, name: it.name, logo: it.logo || "", cat: it.cat || "", on }) })).json();
  } catch (e) {}
  if (kind !== "live") S.vod[kind === "movie" ? "movies" : "shows"] = null;   // refresh My list
  return on;
}

/* ==================================================== arrange favourites
   Drag the handle (or use the arrows) to put favourite channels or My list
   in your own order. Saved per profile on the box. */
function arrange(kind, items) {
  const box = $("#arrange"), list = $("#arrList");
  $("#arrTitle").textContent = kind === "live" ? "Arrange favourite channels" : "Arrange My list";
  list.innerHTML = "";
  for (const it of items) {
    const li = h("li", "arr-item", `<span class="arr-grip" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01"/></svg></span>
      <span class="arr-logo">${it.logo ? imgTag(it.logo, 80, "", it.name) : `<span class="initials">${esc(initials(it.name))}</span>`}</span>
      <span class="arr-name">${it.num ? `<i>${it.num}</i>` : ""}${esc(it.name)}</span>
      <button class="icon-btn arr-up" aria-label="Move ${esc(it.name)} up"><svg viewBox="0 0 24 24"><path d="M6 15l6-6 6 6"/></svg></button>
      <button class="icon-btn arr-down" aria-label="Move ${esc(it.name)} down"><svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></button>`);
    li.dataset.id = it.id;
    const flash = () => { li.classList.add("moved"); setTimeout(() => li.classList.remove("moved"), 300); };
    $(".arr-up", li).onclick = () => { if (li.previousElementSibling) { list.insertBefore(li, li.previousElementSibling); flash(); } };
    $(".arr-down", li).onclick = () => { if (li.nextElementSibling) { list.insertBefore(li.nextElementSibling, li); flash(); } };
    const grip = $(".arr-grip", li);
    grip.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      li.classList.add("dragging");
      // follow the pointer at page level: moving the row in the list would
      // otherwise drop the drag
      const move = (ev) => {
        if (ev.pointerId !== e.pointerId) return;
        ev.preventDefault();
        const sibs = [...list.children].filter((x) => x !== li);
        const after = sibs.find((x) => { const r = x.getBoundingClientRect(); return ev.clientY < r.top + r.height / 2; });
        if (after) { if (li.nextElementSibling !== after) list.insertBefore(li, after); }
        else if (list.lastElementChild !== li) list.appendChild(li);
        const r = list.getBoundingClientRect();             // scroll the list near its edges
        if (ev.clientY < r.top + 40) list.scrollTop -= 12; else if (ev.clientY > r.bottom - 40) list.scrollTop += 12;
      };
      const up = (ev) => {
        if (ev.pointerId !== e.pointerId) return;
        li.classList.remove("dragging");
        window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
      };
      window.addEventListener("pointermove", move, { passive: false });
      window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
    });
    list.appendChild(li);
  }
  box.hidden = false;
  document.body.classList.add("locked");
  const close = () => { box.hidden = true; if ($("#player").hidden && $("#sheet").hidden) document.body.classList.remove("locked"); };
  $("#arrCancel").onclick = close;
  $("#arrSave").onclick = async () => {
    const ids = [...list.children].map((li) => li.dataset.id);
    try {
      S.favs = await (await fetch(api("/api/favs_order"), { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind, ids }) })).json();
    } catch (e) { return toast("Couldn’t save the order. Try again."); }
    close();
    toast("Order saved");
    if (kind === "live") renderLive();
    else { S.vod[kind === "movie" ? "movies" : "shows"] = null; loadVod(S.tab); }
  };
}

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
const SECTIONS = ["Entertainment", "Movies", "Music", "Sports", "News", "Kids", "Documentaries"];
const CHIPS = ["Entertainment", "Movies", "Sports", "Kids", "News", "Documentaries", "Music"];

S.liveMode = LS.get("liveMode") === "grid" ? "grid" : "list";
async function loadLive() {
  $("#topbar").classList.add("solid");
  if (S.live) { renderLive(); return; }
  $("#guide").innerHTML = Array.from({ length: 9 }, () => '<div class="sk-row"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>').join("");
  $("#genreRail").innerHTML = "";
  try {
    await swr(api("/api/live"), (d) => {
      S.live = d.map((c) => ({ ...c, g: c.g || "Entertainment", sec: c.sec || c.g || "Entertainment",
                                sources: c.sources && c.sources.length ? c.sources : [{ id: c.id, label: "HD" }] }));
      if (S.tab === "live") renderLive();
    });
  } catch (e) {
    $("#guide").innerHTML = "";
    showStatus("Couldn’t load channels", "Your TV service didn’t answer. Check the box is online, then reopen the app.");
  }
}

function renderLive() {
  const q = $("#search").value.trim().toLowerCase();
  const list = q ? S.live.filter((c) => c.name.toLowerCase().includes(q) || String(c.num || "") === q) : S.live;
  const favList = list.filter((c) => isFav("live", c.key));
  const fo = (c) => { const f = S.favs["live:" + c.key]; return f && Number.isInteger(f.o) ? f.o : 1e6; };
  favList.sort((a, b) => fo(a) - fo(b));     // your order (Sky order for any not yet arranged)
  const counts = {};
  for (const c of list) counts[c.g] = (counts[c.g] || 0) + 1;
  if (S.genre === "Favourites" && !favList.length) S.genre = "All";

  const rail = $("#genreRail");
  rail.innerHTML = "";
  const modes = h("div", "live-mode");
  modes.setAttribute("role", "group"); modes.setAttribute("aria-label", "View");
  for (const [k, label] of [["list", "Channels"], ["grid", "TV guide"]]) {
    const mb = h("button", S.liveMode === k ? "on" : "", label);
    mb.setAttribute("aria-pressed", S.liveMode === k ? "true" : "false");
    mb.addEventListener("click", () => { S.liveMode = k; LS.set("liveMode", k); renderLive(); });
    modes.appendChild(mb);
  }
  rail.appendChild(modes);
  const chips = ["All", ...(favList.length ? ["Favourites"] : []), ...CHIPS];
  for (const g of chips) {
    const n = g === "All" ? list.length : g === "Favourites" ? favList.length : counts[g] || 0;
    if (!n && g !== "All") continue;
    const b = h("button", "genre" + (S.genre === g ? " active" : ""),
      `<span>${g === "All" ? "All channels" : g}</span><span class="n">${n}</span>`);
    b.addEventListener("click", () => { S.genre = g; renderLive(); window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" }); });
    rail.appendChild(b);
  }

  const guide = $("#guide");
  guide.innerHTML = "";
  $("#status").hidden = true;
  let sections;
  if (S.genre === "All") {
    const by = {};
    for (const c of list) (by[c.sec] = by[c.sec] || []).push(c);
    sections = SECTIONS.filter((s) => by[s]).map((s) => [s, by[s]]);
    Object.keys(by).filter((s) => !SECTIONS.includes(s)).forEach((s) => sections.push([s, by[s]]));
  } else if (S.genre === "Favourites") {
    sections = [["Favourites", favList]];
  } else {
    sections = [[S.genre, list.filter((c) => c.g === S.genre)]];
  }
  sections = sections.filter(([, items]) => items.length);
  S.liveShown = sections.flatMap(([, items]) => items);
  if (!sections.length) {
    showStatus(q ? `No channels match “${q}”` : "No channels here", q ? "Try a shorter search, or a channel number." : "");
    return;
  }
  $("#liveView").classList.toggle("grid-mode", S.liveMode === "grid");
  if (S.liveMode === "grid") return renderGrid(S.liveShown);
  const queue = [];
  for (const [g, items] of sections) {
    const sec = h("section", "guide-section");
    sec.innerHTML = `<h2>${esc(g)}</h2>`;
    if (g === "Favourites" && items.length > 1) {
      const ab = h("button", "arr-open", "Arrange");
      ab.addEventListener("click", () => arrange("live", items.map((c) => ({ id: c.key, name: c.name, logo: c.logo, num: c.num }))));
      $("h2", sec).appendChild(ab);
    }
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
/* ============================================================ TV guide grid
   Sky-style: channels down the side, the next hours across, a line at the
   current time. Programme data is fetched only for rows that come into view. */
const EG = { from: 0, to: 0, px: 0, data: new Map(), sched: new Map(), q: new Set(), t: 0, io: null, nowTimer: 0 };
const egX = (t) => (t - EG.from) / 1800 * EG.px;
function renderGrid(chans) {
  const guide = $("#guide");
  const now = Date.now() / 1000;
  EG.px = document.body.classList.contains("tesla") ? 300 : innerWidth < 700 ? 170 : 230;
  EG.from = Math.floor(now / 1800) * 1800 - 1800;          // half an hour back
  EG.to = EG.from + 9 * 3600;
  const W = egX(EG.to);
  let times = "";
  for (let t = EG.from; t < EG.to; t += 1800) times += `<span style="left:${egX(t)}px">${hhmm(t)}</span>`;
  guide.innerHTML = `<div class="eg" id="eg">
      <div class="eg-head"><div class="eg-corner">${new Date().toLocaleDateString("en-GB", { weekday: "long" })}</div>
        <div class="eg-times" style="width:${W}px">${times}</div></div>
      <div class="eg-body" style="--w:${W}px"><div class="eg-now" aria-hidden="true"></div></div>
    </div>
    <div class="eg-pop" id="egPop" hidden></div>`;
  const eg = $("#eg"), body = $(".eg-body", eg);
  if (EG.io) EG.io.disconnect();
  EG.io = new IntersectionObserver((es) => {
    for (const e of es) if (e.isIntersecting) { EG.io.unobserve(e.target); egWant(e.target.dataset.id); }
    egFlush();
  }, { root: eg, rootMargin: "400px 0px" });
  let i = 0;
  const step = () => {
    const frag = document.createDocumentFragment();
    const end = Math.min(chans.length, i + (i === 0 ? 40 : 160));
    for (; i < end; i++) frag.appendChild(egRow(chans[i]));
    body.appendChild(frag);
    if (i < chans.length) requestAnimationFrame(step);
  };
  step();
  const placeNow = () => {
    const x = egX(Date.now() / 1000);
    eg.style.setProperty("--now", x + "px");
    $$(".eg-prog", eg).forEach((b) => egState(b));
  };
  placeNow();
  clearInterval(EG.nowTimer); EG.nowTimer = setInterval(() => { if ($("#eg")) placeNow(); else clearInterval(EG.nowTimer); }, 30000);
  requestAnimationFrame(() => { eg.scrollLeft = Math.max(0, egX(now) - 160); });
}
function egRow(c) {
  const r = h("div", "eg-row");
  r.dataset.id = c.id;
  const ch = h("button", "eg-ch", `<span class="eg-num">${c.num || ""}</span>
      <span class="eg-logo">${c.logo ? imgTag(c.logo, 90, "", c.name) : `<span class="initials">${esc(initials(c.name))}</span>`}</span>
      <span class="eg-name">${esc(c.name)}</span>`);
  ch.setAttribute("aria-label", `Watch ${c.name}`);
  ch.addEventListener("click", () => playLive(c));
  const progs = h("div", "eg-progs");
  r.append(ch, progs);
  r._c = c;
  const have = EG.data.get(String(c.id));
  if (have && Date.now() - have.at < 600000) egFill(r); else EG.io.observe(r);
  return r;
}
function egWant(id) { EG.q.add(id); }
function egFlush() {
  clearTimeout(EG.t);
  EG.t = setTimeout(async () => {
    const ids = [...EG.q].slice(0, 40);
    ids.forEach((x) => EG.q.delete(x));
    if (!ids.length) return;
    try {
      const d = await getJSON("/api/epg_grid?ids=" + ids.join(","));
      for (const id of ids) EG.data.set(id, { at: Date.now(), list: d[id] || [] });
    } catch (e) { for (const id of ids) EG.data.set(id, { at: Date.now() - 540000, list: [] }); }
    // recorded channels: earlier programmes to catch up on
    const rows = ids.map((id) => document.querySelector(`.eg-row[data-id="${id}"]`)).filter(Boolean);
    await Promise.all(rows.filter((r) => r._c && r._c.arch && !EG.sched.has(String(r._c.archId || r._c.id))).map(async (r) => {
      const sid = String(r._c.archId || r._c.id);
      try { EG.sched.set(sid, await getJSON("/api/schedule?id=" + sid)); } catch (e) { EG.sched.set(sid, []); }
    }));
    rows.forEach(egFill);
    if (EG.q.size) egFlush();
  }, 60);
}
function egFill(r) {
  const c = r._c, box = $(".eg-progs", r);
  const now = Date.now() / 1000;
  let list = (EG.data.get(String(c.id)) || {}).list || [];
  if (c.arch) {
    const past = (EG.sched.get(String(c.archId || c.id)) || []).filter((p) => p.end > EG.from && p.end <= now + 60);
    const first = list.length ? list[0].start : Infinity;
    list = [...past.filter((p) => p.end <= first + 60).map((p) => ({ ...p, catchup: p.archive })), ...list];
  }
  list = list.filter((p) => p.end > EG.from && p.start < EG.to).sort((a, b) => a.start - b.start);
  if (!list.length) { box.innerHTML = `<div class="eg-empty">No guide information</div>`; return; }
  box.innerHTML = "";
  let last = EG.from;
  for (const p of list) {
    const st = Math.max(p.start, EG.from, last), en = Math.min(p.end, EG.to);
    if (en <= st) continue;
    const b = h("button", "eg-prog", `<b>${esc(p.title || "Programme")}</b><span>${hhmm(p.start)}–${hhmm(p.end)}</span>`);
    b.style.left = egX(st) + "px";
    b.style.width = Math.max(4, egX(en) - egX(st) - 3) + "px";
    b._p = p; b._c = c;
    egState(b);
    b.addEventListener("click", () => egTap(b));
    box.appendChild(b);
    last = en;
  }
}
function egState(b) {
  const p = b._p, now = Date.now() / 1000;
  b.classList.toggle("now", p.start <= now && p.end > now);
  b.classList.toggle("past", p.end <= now);
  b.classList.toggle("can-catchup", p.end <= now && !!p.catchup);
}
function egTap(b) {
  const p = b._p, c = b._c, now = Date.now() / 1000;
  if (p.start <= now && p.end > now) return playLive(c);
  const pop = $("#egPop");
  const when = `${new Date(p.start * 1000).toLocaleDateString("en-GB", { weekday: "short" })} ${hhmm(p.start)}–${hhmm(p.end)}`;
  const action = p.end <= now && p.catchup ? '<button class="btn-primary" data-a="cu"><span>Watch from the start</span></button>'
    : p.end <= now ? "" : `<button class="btn-ghost" data-a="live">Watch ${esc(c.name)} now</button>`;
  pop.innerHTML = `<button class="icon-btn eg-x" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    <p class="eg-pch">${esc(c.name)} · ${when}</p><h3>${esc(p.title || "Programme")}</h3>
    ${p.desc ? `<p class="eg-pdesc">${esc(p.desc)}</p>` : ""}<div class="eg-pact">${action}</div>`;
  pop.hidden = false;
  $(".eg-x", pop).onclick = () => (pop.hidden = true);
  const cu = $('[data-a="cu"]', pop); if (cu) cu.onclick = () => { pop.hidden = true; startCatchup(c, p); };
  const lv = $('[data-a="live"]', pop); if (lv) lv.onclick = () => { pop.hidden = true; playLive(c); };
}

function chRow(c) {
  const playing = S.playing && S.playing.kind === "live" && S.playing.key === c.key;
  const b = h("button", "ch" + (playing ? " playing" : ""));
  b.dataset.id = c.id;
  b.dataset.key = c.key;
  b.innerHTML = `<span class="plate">${c.logo ? imgTag(c.logo, 120, "", c.name) : `<span class="initials">${esc(initials(c.name))}</span>`}</span>
    <span class="num">${c.num || ""}</span>
    <span class="info"><div class="name">${esc(c.name)}${isFav("live", c.key) ? '<span class="fav" aria-label="Favourite">★</span>' : ""}</div><div class="now"></div><div class="bar"><i></i></div></span>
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
    const items = r.items.filter((it) => !isHidden(it));
    if (!items.length) continue;
    if (/my list/i.test(r.title) && items.length > 1) {
      const ab = h("button", "arr-open", "Arrange");
      const fk = kind === "movies" ? "movie" : "series";
      ab.addEventListener("click", () => arrange(fk, items.map((it) => ({ id: it.id, name: it.name, logo: it.logo }))));
      $("h2", sec).appendChild(ab);
    }
    const strip = h("div", "strip");
    for (const it of items) strip.appendChild(poster(it));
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
  if (it.series && pr && pr.t && +it.added > pr.t + 60) extra += `<span class="newep">New episodes</span>`;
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
  const feats = src.items.filter((i) => i.logo && !isHidden(i)).slice(0, 5);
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
  $("#sheetTrailer").hidden = true;
  $("#sheetSeasons").innerHTML = ""; $("#sheetEpisodes").innerHTML = "";
  const amb = $("#sheetAmbient"), bd = $("#sheetBackdrop");
  amb.src = it.logo ? img(it.logo, 200) : ""; amb.hidden = !it.logo;
  bd.hidden = true; bd.removeAttribute("src");
  setPlayButton(it, null);
  setFavButton(it);
  setHideButton(it);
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
  if (d.trailer && /^[\w-]{11}$/.test(d.trailer)) {
    const t = $("#sheetTrailer");
    t.href = "https://www.youtube.com/watch?v=" + d.trailer;
    t.hidden = false;
  }
  if (it.series) renderSeasons(it, d.seasons || []);
  setPlayButton(it, d);
}
const isHidden = (it) => !!S.hidden[(it.series ? "series:" : "movie:") + it.id];
function setHideButton(it) {
  const b = $("#sheetHide"), kind = it.series ? "series" : "movie";
  const draw = () => { const on = isHidden(it); b.setAttribute("aria-pressed", on ? "true" : "false");
                       b.setAttribute("aria-label", on ? "Show this again" : "Not for me"); b.title = on ? "Show this again" : "Not for me"; };
  draw();
  b.onclick = async () => {
    const on = !isHidden(it);
    try {
      S.hidden = await (await fetch(api("/api/hidden"), { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind, id: it.id, cat: it.cat || "", on }) })).json();
    } catch (e) {}
    draw();
    S.vod[kind === "movie" ? "movies" : "shows"] = null;
    if (on) { history.back(); toast("Got it. We’ll show less like this."); setTimeout(() => S.tab !== "live" && loadVod(S.tab), 300); }
  };
}
function setFavButton(it) {
  const b = $("#sheetFav"), kind = it.series ? "series" : "movie";
  const on = isFav(kind, it.id);
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.setAttribute("aria-label", on ? "Remove from my list" : "Add to my list");
  b.onclick = async () => {
    const now = await toggleFav(kind, it);
    b.setAttribute("aria-pressed", now ? "true" : "false");
    b.setAttribute("aria-label", now ? "Remove from my list" : "Add to my list");
  };
}
function setPlayButton(it, d) {
  const btn = $("#sheetPlay"), again = $("#sheetRestart");
  const pr = S.prog[progKey(it)];
  let label = "Play", action = () => playMovie(it, false);
  again.hidden = true;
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
    } else { label = d ? "No episodes yet" : "Loading episodes"; action = () => {}; }
  } else if (pr && !pr.done && pr.pos > 30) {
    label = "Resume";
    if (pr.dur) label += ` (${Math.max(1, Math.round((pr.dur - pr.pos) / 60))} min left)`;
    action = () => playMovie(it, true);
    again.hidden = false;
    again.onclick = () => playMovie(it, false);
  } else if (pr && pr.done) { label = "Play again"; }
  btn.innerHTML = ICON.play + `<span>${esc(label)}</span>`;
  btn.onclick = action;
  // get the box ready while you read the page, so Play starts sooner
  let target = null;
  if (!it.series) target = { kind: "movie", id: it.id };
  else if (pr && pr.ep_id && !pr.done) target = { kind: "episode", id: pr.ep_id };
  else if (pr && pr.done) { const n = nextEpisode((d && d.seasons) || [], pr.ep_id); if (n) target = { kind: "episode", id: n.ep.id }; }
  else if (d && d.seasons && d.seasons[0] && d.seasons[0].episodes[0]) target = { kind: "episode", id: d.seasons[0].episodes[0].id };
  if (target && target.id && S.prepared !== target.kind + target.id) {
    S.prepared = target.kind + target.id;
    fetch(`/api/prepare?kind=${target.kind}&id=${encodeURIComponent(target.id)}`, { method: "POST" }).catch(() => {});
  }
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
/* Versions of channels that failed recently (for anyone in the house): start
   on one that works instead of waiting for a dead one to time out. */
S.srcBad = new Set();
async function refreshSrcBad() {
  try { S.srcBad = new Set(await getJSON("/api/srcbad")); } catch (e) {}
}
refreshSrcBad();
setInterval(() => { if (!document.hidden) refreshSrcBad(); }, 5 * 60000);
function playLive(c) {
  const sources = c.sources || [{ id: c.id, label: "HD" }];
  let src = sources.findIndex((x) => !S.srcBad.has(x.id));
  if (src < 0) src = 0;
  startPlaying({ kind: "live", id: c.id, key: c.key, name: c.name, cat: c.cat, num: c.num, logo: c.logo,
                 arch: c.arch || 0, archId: c.archId || null, ch: c,
                 sources, src, dead: [] }, 0);
}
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

function setChrome(m) {
  const live = m.kind === "live";
  $("#player").classList.toggle("is-live", live);
  $("#nowName").textContent = live ? (m.num ? m.num + "  " : "") + m.name : m.name;
  $("#nowSub").textContent = live ? "" : m.kind === "series" ? [epLabel(m.season, m.ep_num), m.ep_name].filter(Boolean).join("  ") : "";
  if (live) { const c = epg.get(String(m.id)); if (c) { const { cur } = nowNext(c.list); if (cur) $("#nowSub").textContent = "Now: " + cur.title; } }
  const fb = $("#favBtn");
  fb.setAttribute("aria-pressed", live && isFav("live", m.key) ? "true" : "false");
  $("#restartBtn").hidden = !(live && m.arch > 0);
  $("#liveBtn").hidden = m.kind !== "catchup";
  if (m.kind === "catchup") {
    $("#nowName").textContent = m.name;
    $("#nowSub").textContent = `${m.ch.name}, from ${hhmm(m.start)}`;
  }
  const arch = (m.ch && m.ch.arch) || 0;
  $("#mgTabs").hidden = !arch;
  if (!arch) setMgTab("channels");
  renderSources();
}
function renderSources() {
  const m = S.playing, btn = $("#srcBtn"), menu = $("#srcMenu");
  menu.hidden = true; btn.setAttribute("aria-expanded", "false");
  if (!m || m.kind !== "live" || !m.sources || m.sources.length < 2) { btn.hidden = true; return; }
  btn.hidden = false;
  btn.textContent = m.sources[m.src].label;
  menu.innerHTML = "";
  m.sources.forEach((s, i) => {
    const b = h("button", (i === m.src ? "on" : "") + (m.dead.includes(i) ? " dead" : ""), `<span>${esc(s.label)}</span>`);
    b.setAttribute("role", "menuitem");
    b.onclick = () => { menu.hidden = true; switchSource(i, false); };
    menu.appendChild(b);
  });
}
$("#srcBtn").addEventListener("click", (e) => {
  e.stopPropagation();
  const menu = $("#srcMenu");
  menu.hidden = !menu.hidden;
  $("#srcBtn").setAttribute("aria-expanded", menu.hidden ? "false" : "true");
  wake();
});
document.addEventListener("click", (e) => { if (!e.target.closest(".src-wrap")) $("#srcMenu").hidden = true; });

async function startPlaying(m, pos) {
  if (bedtimeNow(S.profile)) { checkBedtime(); return; }
  if (S.upNextClear) S.upNextClear();
  const P = $("#player");
  const wasOpen = !P.hidden;
  if (wasOpen) saveProgress();
  S.playing = m; S.resume = pos || 0; S.offset = 0; S.total = 0; S.vodKey = "";
  subsLoad("");
  setChrome(m);
  $("#playerError").hidden = true;
  $$(".ch.playing").forEach((e) => e.classList.remove("playing"));
  if (m.kind === "live") $$(`.ch[data-key="${CSS.escape(m.key)}"]`).forEach((e) => e.classList.add("playing"));
  if (!wasOpen) { P.hidden = false; document.body.classList.add("locked"); pushView("player"); }
  wake();
  post("/api/watch", { type: m.kind, id: m.kind === "live" ? m.key : m.id, name: m.name, cat: m.cat });
  if (P.classList.contains("guide-open")) drawMiniGuide();

  if (m.kind === "live") { load(`/play/${m.sources[m.src].id}.m3u8`, true); return; }

  // films & episodes: ask the box how this one plays on this device
  teardown(false);
  $("#spinner").hidden = false;
  const vid = m.kind === "movie" ? m.id : m.ep_id;
  try {
    const r = await getJSON(api(`/api/vodplay?kind=${m.kind === "movie" ? "movie" : "episode"}&id=${vid}&start=${Math.floor(S.resume)}&hevc=${HEVC_OK ? 1 : 0}${m.kind === "series" ? "&series=" + m.id : ""}`));
    if (S.playing !== m) return;
    S.total = r.duration || 0;
    if (r.mode === "hls") {
      if (r.hint === "hevc" && !HEVC_OK) {
        fetch("/api/stop", { method: "POST", keepalive: true }).catch(() => {});
        return playerError("This picture can’t show in this browser", "This title uses HEVC video, which this browser can’t decode. It plays on the iPad.");
      }
      S.offset = r.offset || 0;
      S.vodKey = ((r.url || "").match(/\/vod\/([^/]+)\//) || [])[1] || "";
      subsLoad(r.subs || "");
      S.resume = r.seek || 0;
      load(r.url, true, true);
    } else {
      load(r.url, false);
    }
  } catch (e) {
    if (S.playing !== m) return;
    failover();
  }
}

function load(url, isHls, isVodHls) {
  teardown(false);
  const v = $("#video");
  $("#spinner").hidden = false;
  const m = S.playing;
  const onMeta = () => {
    if (S.resume > 30 && (!v.duration || !isFinite(v.duration) || S.resume < v.duration * 0.95)) { try { v.currentTime = S.resume; } catch (e) {} }
    v.play().catch(() => {});
  };
  armStall(m);
  if (isHls && (NATIVE_HLS || !(window.Hls && Hls.isSupported())) && v.canPlayType("application/vnd.apple.mpegurl")) {
    v.src = url; v.addEventListener("loadedmetadata", onMeta, { once: true });      // Safari/iPad: native HLS
  } else if (isHls && window.Hls && Hls.isSupported()) {
    hls = new Hls({ maxBufferLength: isVodHls ? 120 : 30, maxMaxBufferLength: isVodHls ? 600 : 60, backBufferLength: 30, startPosition: isVodHls ? (S.resume || 0) : -1,
                    manifestLoadingMaxRetry: 1, levelLoadingMaxRetry: 3, fragLoadingMaxRetry: 4 });
    hls.on(Hls.Events.BUFFER_CODECS, (e, d) => {
      const vc = d.video && (d.video.codec || "");
      if (/^(hvc1|hev1)/.test(vc) && !HEVC_OK) {
        if (m.kind === "live" && nextSource(m) >= 0) return failover("This version uses HEVC");
        playerError("This picture can’t show in this browser", "It uses HEVC video, which this browser can’t decode. It plays on the iPad.");
      }
    });
    hls.on(Hls.Events.MANIFEST_PARSED, () => v.play().catch(() => {}));
    hls.on(Hls.Events.ERROR, (e, d) => {
      // 410 = stopped from the Status page: stop now, don't play out the buffer
      if (d.response && d.response.code === 410 && S.playing === m && !m.gone) { m.gone = true; return failover(); }
      if (!d.fatal || S.playing !== m) return;
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR && /manifest|level/i.test(d.details || "")) return failover();
      if (d.type === Hls.ErrorTypes.NETWORK_ERROR) hls.startLoad();
      else if (d.type === Hls.ErrorTypes.MEDIA_ERROR) hls.recoverMediaError();
      else failover();
    });
    hls.loadSource(url); hls.attachMedia(v);
  } else {
    v.src = url; v.addEventListener("loadedmetadata", onMeta, { once: true });
  }
  clearInterval(saveTimer);
  saveTimer = setInterval(saveProgress, 10000);
  vbShow(!!m && m.kind !== "live" && vbTotal() > 0);
}

/* ---- start over & catch-up (channels the provider records) ---- */
async function startCatchup(ch, prog) {
  const P = $("#player");
  const m = { kind: "catchup", id: ch.archId || ch.id, ch, name: prog.title || ch.name, start: prog.start, end: prog.end };
  S.playing = m; S.resume = 0; S.offset = 0; S.total = Math.max(0, prog.end - prog.start);
  if (P.hidden) { P.hidden = false; document.body.classList.add("locked"); pushView("player"); }
  P.classList.remove("guide-open");
  setChrome(m);
  $("#playerError").hidden = true;
  wake(); teardown(false); $("#spinner").hidden = false;
  try {
    const r = await getJSON(api(`/api/catchup?id=${m.id}&start=${prog.start}&end=${prog.end}`));
    if (S.playing !== m) return;
    load(r.url, true, true);
  } catch (e) {
    if (S.playing !== m) return;
    playerError("This programme isn’t available to catch up", "Your TV service doesn’t have a recording of it. Try another programme, or go back to live.");
  }
}
$("#restartBtn").addEventListener("click", async () => {
  const m = S.playing;
  if (!m || m.kind !== "live") return;
  let c = epg.get(String(m.id));
  if (!c) { try { const d = await getJSON(api("/api/epg?ids=" + m.id)); c = { list: d[m.id] || [] }; epg.set(String(m.id), { ...c, at: Date.now() }); } catch (e) { c = { list: [] }; } }
  const { cur } = nowNext(c.list || []);
  if (!cur) return toast("No programme times for this channel yet.");
  startCatchup(m.ch, cur);
});
$("#liveBtn").addEventListener("click", () => { const m = S.playing; if (m && m.ch) playLive(m.ch); });

let mgTab = "channels";
function setMgTab(t) {
  mgTab = t;
  $$("#mgTabs button").forEach((b) => b.classList.toggle("on", b.dataset.mg === t));
}
$$("#mgTabs button").forEach((b) => b.addEventListener("click", () => { setMgTab(b.dataset.mg); drawMiniGuide(); }));
async function drawEarlier() {
  const g = $("#mgBody"), ch = S.playing && S.playing.ch;
  if (!ch) return;
  g.innerHTML = '<div class="status" style="padding:30px 10px">Loading earlier programmes…</div>';
  let list = [];
  try { list = await getJSON(api("/api/schedule?id=" + (ch.archId || ch.id))); } catch (e) {}
  if (mgTab !== "earlier") return;
  if (!list.length) { g.innerHTML = '<div class="status" style="padding:30px 10px">No recordings on this channel yet.</div>'; return; }
  g.innerHTML = "";
  let lastDay = "";
  const today = new Date().toDateString(), yest = new Date(Date.now() - 864e5).toDateString();
  for (const p of list) {
    const d = new Date(p.start * 1000), ds = d.toDateString();
    if (ds !== lastDay) {
      lastDay = ds;
      g.appendChild(h("div", "prog day", ds === today ? "Today" : ds === yest ? "Yesterday" : d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" })));
    }
    const b = h("button", "prog", `<b>${hhmm(p.start)}</b><span>${esc(p.title || "Programme")}</span>`);
    b.onclick = () => startCatchup(ch, p);
    g.appendChild(b);
  }
}

/* a channel version that doesn't start within 12 s counts as dead */
function armStall(m) {
  clearTimeout(stallTimer);
  // films are already waiting on the box when they get here, but a slow TV
  // service can still take a while for the first picture: be patient
  const wait = m && m.kind !== "live" ? 30000 : 12000;
  stallTimer = setTimeout(() => { if (S.playing === m && $("#video").readyState < 3) failover(); }, wait);
}
function nextSource(m) {
  if (!m || m.kind !== "live") return -1;
  for (let i = 0; i < m.sources.length; i++) if (i !== m.src && !m.dead.includes(i)) return i;
  return -1;
}
function switchSource(i, auto) {
  const m = S.playing;
  if (!m || m.kind !== "live" || i < 0) return;
  m.src = i;
  renderSources();
  if (auto) toast("Trying another version of " + m.name);
  load(`/play/${m.sources[i].id}.m3u8`, true);
}
/* The plan plays one thing at a time. When the provider turns a stream away
   because it is still counting the last thing watched (or another device),
   wait for the slot to free and retry, instead of blaming a working channel. */
const WAIT_MS = 60000;
async function account() { try { return await getJSON("/api/account?fresh=1"); } catch (e) { return {}; } }
const slotFull = (a) => !!a.max && a.active >= a.max;

/* Something that WAS playing dropped (connection blip, box restart): pick up
   where it stopped instead of ending or freezing. At most 3 times in 2 minutes. */
function canRecover(m) {
  m.recov = (m.recov || []).filter((t) => Date.now() - t < 120000);
  if (m.recov.length >= 3) return false;
  m.recov.push(Date.now());
  return true;
}
function recover(m) {
  const v = $("#video");
  toast("Reconnecting…");
  if (m.kind === "live") return load(`/play/${m.sources[m.src].id}.m3u8`, true);
  startPlaying(m, Math.max(0, Math.floor(S.offset + (v.currentTime || 0)) - 2));
}

async function failover(why) {
  const m = S.playing;
  if (!m) return;
  clearTimeout(stallTimer);
  clearTimeout(S.midStall);
  const started = $("#video").currentTime > 2;
  const acct = await account();
  if (S.playing !== m) return;
  if (acct.stopped) {
    teardown();
    return playerError("Stopped from the Status page", "Everything playing was stopped. Pick something to start watching again.");
  }
  // the picture is playing fine: whatever raised this was a false alarm
  const v = $("#video");
  if (!v.paused && !v.ended && v.readyState >= 3 && !m.gone) return;
  if (started && (m.kind === "live" || m.kind === "movie" || m.kind === "series") && canRecover(m)) return recover(m);
  if (!started && (m.kind === "movie" || m.kind === "series") && !m.retried && !(slotFull(acct) && acct.refused)) {
    m.retried = true;
    toast("Still loading. Trying again…");
    return setTimeout(() => { if (S.playing === m) startPlaying(m, S.resume); }, 3000);
  }
  const waits = m.kind === "live" || m.kind === "movie" || m.kind === "series";
  if (waits && slotFull(acct) && acct.refused) {
    if (!m.waitUntil) m.waitUntil = Date.now() + WAIT_MS;
    if (Date.now() < m.waitUntil) return waitForSlot(m, acct);
    return planBusy(m, acct);
  }
  if (m.kind === "live") {
    if (!m.dead.includes(m.src)) m.dead.push(m.src);
    const bad = m.sources[m.src] && m.sources[m.src].id;
    if (bad && !slotFull(acct)) {          // tell the box, so nobody else waits for it
      S.srcBad.add(bad);
      fetch(`/api/srcbad?id=${encodeURIComponent(bad)}`, { method: "POST" }).catch(() => {});
    }
    const n = nextSource(m);
    if (n >= 0) return switchSource(n, true);
  }
  // nothing left to try: say why, plainly
  if (slotFull(acct) && !acct.mine) {
    return planBusy(m, acct);
  } else if (m.kind === "catchup") {
    playerError("This programme isn’t available to catch up", "Try another programme, or go back to live.");
  } else if (m.kind === "live") {
    playerError("This channel isn’t on right now", m.sources.length > 1 ? `None of its ${m.sources.length} versions are sending a picture. Try another channel, or come back later.` : "Try another channel, or come back in a few minutes.");
  } else {
    playerError("This won’t play right now", "Your TV service didn’t send this title. Try again in a minute, or pick something else.");
  }
}

function retryPlaying(m) {
  if (S.playing !== m) return;
  $("#playerError").hidden = true;
  if (m.kind === "live") load(`/play/${m.sources[m.src].id}.m3u8`, true);
  else startPlaying(m, S.resume);
}

function waitForSlot(m, acct) {
  teardown(false);                       // stop knocking while we wait
  const box = $("#playerError");
  const ours = acct.mine;
  box.innerHTML = `<div class="wait-ring" aria-hidden="true"></div>
    <strong>${ours ? "Switching over" : "Waiting for your plan to free up"}</strong>
    <p>${ours ? "Your TV service is still letting go of what you were just watching. This usually takes a few seconds, and up to a minute."
              : "Your TV service says your plan is already in use. If something else is playing, stop it and this will start by itself."}</p>
    <div class="row"><button class="btn-primary" data-e="back"><span>Back</span></button></div>`;
  box.hidden = false; $("#spinner").hidden = true;
  $('[data-e="back"]', box).onclick = leavePlayer;
  const began = Date.now();
  const tick = async () => {
    if (S.playing !== m) return;
    const a = await account();
    if (S.playing !== m) return;
    if (!slotFull(a) || Date.now() - began > 14000 || Date.now() > m.waitUntil) return retryPlaying(m);
    S.waitTimer = setTimeout(tick, 4000);
  };
  S.waitTimer = setTimeout(tick, 3000);
}

function planBusy(m, acct) {
  const one = !acct.max || acct.max === 1;
  playerError("Your plan is in use somewhere else",
    `Your TV service plays ${one ? "one thing" : acct.max + " things"} at a time and says it’s busy. A Fire Stick or TV app left on a channel counts, even with the TV switched off. Stop it there, then try again.`,
    () => { m.waitUntil = 0; retryPlaying(m); });
}

function teardown(save = true) {
  clearInterval(saveTimer);
  clearTimeout(stallTimer);
  clearTimeout(S.midStall);
  clearTimeout(S.waitTimer);
  if (save) saveProgress();
  if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
  const v = $("#video");
  v.pause(); v.removeAttribute("src"); try { v.load(); } catch (e) {}
}
function saveProgress() {
  const m = S.playing, v = $("#video");
  if (!m || (m.kind !== "movie" && m.kind !== "series") || v.currentTime < 5) return;
  const dur = S.total || (isFinite(v.duration) ? v.duration : 0);
  if (!dur) return;
  const pos = S.offset + v.currentTime;
  const body = { kind: m.kind, id: m.id, name: m.name, cat: m.cat, logo: m.logo || "", pos, dur };
  if (m.kind === "series") Object.assign(body, { ep_id: m.ep_id, ep_name: m.ep_name, ep_num: m.ep_num, season: m.season });
  const key = (m.kind === "series" ? "series:" : "movie:") + m.id;
  S.prog[key] = { ...(S.prog[key] || {}), ...body, done: pos / dur > 0.93 };
  post("/api/progress", body);
}
function playerError(title, body, retry) {
  clearTimeout(stallTimer);
  clearTimeout(S.waitTimer);
  const box = $("#playerError");
  const live = S.playing && S.playing.kind === "live";
  box.innerHTML = `<strong>${esc(title)}</strong><p>${esc(body)}</p><div class="row">
    ${retry ? '<button class="btn-ghost" data-e="retry">Try again</button>' : live ? '<button class="btn-ghost" data-e="next">Next channel</button>' : ""}
    <button class="btn-primary" data-e="back"><span>Back</span></button></div>`;
  box.hidden = false; $("#spinner").hidden = true;
  $('[data-e="back"]', box).onclick = leavePlayer;
  const r = $('[data-e="retry"]', box); if (r) r.onclick = retry;
  const n = $('[data-e="next"]', box); if (n) n.onclick = () => zap(1);
}
function closePlayer() {
  if (S.upNextClear) S.upNextClear();
  teardown(true);
  try { navigator.sendBeacon ? navigator.sendBeacon("/api/stop") : fetch("/api/stop", { method: "POST", keepalive: true }); } catch (e) {}
  vbShow(false);
  subsLoad("");
  const P = $("#player");
  P.hidden = true; P.classList.remove("guide-open", "idle");
  $("#srcMenu").hidden = true;
  S.playing = null;
  $$(".ch.playing").forEach((e) => e.classList.remove("playing"));
  if ($("#sheet").hidden && $("#picker").hidden) document.body.classList.remove("locked");
  const back = refreshProgress().then(() => {
    if (sheetItem) getDetails(sheetItem).then((d) => setPlayButton(sheetItem, d));   // "Resume (x min left)"
  });
  if (S.tab !== "live") { S.vod[S.tab] = null; back.then(() => loadVod(S.tab)); }
  else if (S.live) renderLive();   // stars / favourites may have changed
}
const vid = $("#video");
vid.addEventListener("playing", () => { $("#spinner").hidden = true; $("#playerError").hidden = true; clearTimeout(stallTimer); clearTimeout(S.midStall); if (S.playing) S.playing.waitUntil = 0; });
vid.addEventListener("waiting", () => {
  $("#spinner").hidden = false;
  const m = S.playing;
  clearTimeout(S.midStall);
  if (!m || vid.currentTime <= 2) return;
  if (S.vodKey && (m.kind === "movie" || m.kind === "series")) return catchUpWait(m, S.vodKey);
  // frozen part-way through for 20 s: reconnect
  S.midStall = setTimeout(() => { if (S.playing === m && vid.readyState < 3) failover(); }, 20000);
  // Safari plays without hls.js: a quick check tells us if it was stopped on purpose
  if (!hls) setTimeout(async () => {
    if (S.playing !== m || vid.readyState >= 3) return;
    try { if ((await getJSON("/api/account")).stopped) failover(); } catch (e) {}
  }, 3000);
});

/* A film is prepared on the box as it plays. If playback catches up with the
   preparation (a slow TV service), restarting would only make it slower: wait
   until ~40 s more is ready, then carry on in one go instead of stop-start.
   Only if the preparation has actually died do we reconnect. */
async function catchUpWait(m, key) {
  const v = $("#video");
  let told = false;
  const check = async () => {
    if (S.playing !== m || S.vodKey !== key) return;
    if (v.readyState >= 3 && !v.paused) return;               // already moving again
    if (v.paused && !m.autoPaused) return;                    // you paused it yourself
    let st = {};
    try { st = await getJSON(`/api/vodstate?key=${encodeURIComponent(key)}`); } catch (e) {}
    if (S.playing !== m || S.vodKey !== key) return;
    const ahead = (st.made || 0) - v.currentTime;
    if (st.done || ahead >= 40 || (!st.running && ahead > 3)) {
      if (v.paused) { m.autoPaused = false; v.play().catch(() => {}); }
      return;
    }
    if (!st.running) return failover();                       // preparation died: reconnect
    if (!told && st.rate && st.rate < 1.05) {
      told = true;
      toast("Your TV service is sending this slowly. Pausing to load a bigger chunk.");
    }
    if (!v.paused && ahead < 10) { m.autoPaused = true; v.pause(); }
    S.midStall = setTimeout(check, 3000);
  };
  S.midStall = setTimeout(check, 2500);
}

vid.addEventListener("ended", () => {
  const m = S.playing;
  // stopped well before the real end: the copy was cut short, so carry on
  if (m && (m.kind === "movie" || m.kind === "series") && S.total &&
      S.offset + vid.currentTime < S.total - Math.min(90, S.total * 0.05) && canRecover(m)) return recover(m);
  saveProgress();
  if (m && m.kind === "series") {         // "Next episode" card, plays itself after 10 s
    getDetails({ id: m.id, series: true }).then((d) => {
      const n = nextEpisode(d.seasons || [], m.ep_id);
      if (n && S.playing === m) showUpNext(m, n);
    });
  }
});
function showUpNext(m, n) {
  const box = $("#upNext"), bar = $("#unBar");
  $("#unTitle").textContent = [epLabel(n.se.season, n.ep.num), n.ep.title].filter(Boolean).join("  ");
  box.hidden = false;
  bar.style.transition = "none"; bar.style.width = "0%";
  requestAnimationFrame(() => requestAnimationFrame(() => { bar.style.transition = "width 10s linear"; bar.style.width = "100%"; }));
  let timer = null;
  const clear = () => { clearTimeout(timer); box.hidden = true; S.upNextClear = null; };
  const go = () => { clear(); playEpisode({ id: m.id, name: m.name, cat: m.cat, logo: m.logo }, n.se, n.ep, 0); };
  timer = setTimeout(go, 10000);
  $("#unPlay").onclick = go;
  $("#unCancel").onclick = clear;
  S.upNextClear = clear;
  wake();
}
vid.addEventListener("error", () => {
  // only a real error on what's loaded now: a switch can deliver a late error
  // from the previous source, which used to put up a false "won't play"
  if (!hls && S.playing && vid.getAttribute("src") && vid.error && vid.error.code !== 1) failover();
});

/* ---- films, episodes & catch-up: our own time bar ------------------------
   The video's built-in bar can only show the part the box has prepared so
   far (and Safari calls that "Live Broadcast"). This one always shows the
   whole length. Jumping into a prepared part is instant; anywhere else, the
   box starts preparing from that point. */
const VB = { on: false, drag: false };
function fmtT(x) {
  x = Math.max(0, Math.floor(x || 0));
  const h = Math.floor(x / 3600), mm = Math.floor(x % 3600 / 60), ss = String(x % 60).padStart(2, "0");
  return h ? `${h}:${String(mm).padStart(2, "0")}:${ss}` : `${mm}:${ss}`;
}
function vbTotal() {
  if (S.total > 0) return S.total;
  return isFinite(vid.duration) && vid.duration > 0 && !S.offset ? vid.duration : 0;
}
const vbAbs = () => S.offset + (vid.currentTime || 0);
function vbReadyEnd() {                     // furthest point prepared, in film time
  let e = 0;
  try { const sk = vid.seekable; if (sk && sk.length) e = sk.end(sk.length - 1); } catch (x) {}
  return S.offset + (isFinite(e) ? e : 0);
}
function vbShow(on) {
  VB.on = on;
  $("#vodBar").hidden = !on;
  vid.controls = !on;
  if (on) vbDraw();
}
function vbDraw(preview) {
  if (!VB.on) return;
  const T = vbTotal(); if (!T) return;
  const at = preview != null ? preview : vbAbs();
  const pct = (x) => Math.max(0, Math.min(100, x / T * 100));
  $("#vbDone").style.width = pct(at) + "%";
  $("#vbKnob").style.left = pct(at) + "%";
  const r0 = pct(S.offset), r1 = pct(vbReadyEnd());
  $("#vbReady").style.left = r0 + "%";
  $("#vbReady").style.width = Math.max(0, r1 - r0) + "%";
  $("#vbNow").textContent = fmtT(at);
  $("#vbTotal").textContent = fmtT(T);
  const tr = $("#vbTrack");
  tr.setAttribute("aria-valuemax", Math.round(T)); tr.setAttribute("aria-valuenow", Math.round(at));
  tr.setAttribute("aria-valuetext", `${fmtT(at)} of ${fmtT(T)}`);
  const pb = $("#vbPlay");
  pb.classList.toggle("paused", vid.paused);
  pb.setAttribute("aria-label", vid.paused ? "Play" : "Pause");
}
function seekTo(at) {
  const m = S.playing, T = vbTotal();
  if (!m || !T) return;
  at = Math.max(0, Math.min(T - 2, at));
  const rel = at - S.offset;
  if (rel >= 0 && at <= vbReadyEnd() - 1.5) {             // already prepared: jump
    vid.currentTime = rel;
    return vbDraw();
  }
  if (m.kind === "catchup") return toast("That part isn’t ready yet. Try a little earlier.");
  $("#spinner").hidden = false;                            // prepare from there
  vbDraw(at);
  startPlaying(m, Math.floor(at));
}
(function vbWire() {
  const tr = $("#vbTrack"), tip = $("#vbTip");
  const at = (e) => { const r = tr.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * vbTotal(); };
  const preview = (x) => { vbDraw(x); tip.hidden = false; tip.style.left = (x / vbTotal() * 100) + "%"; tip.textContent = fmtT(x); };
  const done = () => { VB.drag = false; tr.classList.remove("drag"); tip.hidden = true; };
  tr.addEventListener("pointerdown", (e) => {
    if (!vbTotal()) return;
    VB.drag = true; tr.classList.add("drag");
    try { tr.setPointerCapture(e.pointerId); } catch (x) {}
    preview(at(e));
  });
  tr.addEventListener("pointermove", (e) => { if (VB.drag) preview(at(e)); });
  tr.addEventListener("pointerup", (e) => { if (!VB.drag) return; const x = at(e); done(); seekTo(x); });
  tr.addEventListener("pointercancel", () => { done(); vbDraw(); });
  tr.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); seekTo(vbAbs() - 10); }
    if (e.key === "ArrowRight") { e.preventDefault(); e.stopPropagation(); seekTo(vbAbs() + 30); }
  });
  $("#vbPlay").addEventListener("click", () => {
    const m = S.playing;
    if (vid.paused) { if (m) m.autoPaused = false; vid.play().catch(() => {}); } else vid.pause();
    vbDraw();
  });
  $("#vbBack").addEventListener("click", () => seekTo(vbAbs() - 10));
  $("#vbFwd").addEventListener("click", () => seekTo(vbAbs() + 30));
  const pipOK = document.pictureInPictureEnabled || (vid.webkitSupportsPresentationMode && vid.webkitSupportsPresentationMode("picture-in-picture"));
  $("#vbPip").hidden = !pipOK;
  $("#vbPip").addEventListener("click", () => {
    try {
      if (document.pictureInPictureElement) document.exitPictureInPicture();
      else if (vid.requestPictureInPicture) vid.requestPictureInPicture().catch(() => {});
      else vid.webkitSetPresentationMode(vid.webkitPresentationMode === "picture-in-picture" ? "inline" : "picture-in-picture");
    } catch (e) {}
  });
  $("#vbFull").addEventListener("click", () => {
    const P = $("#player");
    if (document.fullscreenElement || document.webkitFullscreenElement) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    else if (P.requestFullscreen) P.requestFullscreen().catch(() => {});
    else if (P.webkitRequestFullscreen) P.webkitRequestFullscreen();
    else if (vid.webkitEnterFullscreen) vid.webkitEnterFullscreen();
  });
  ["timeupdate", "progress", "play", "pause", "durationchange"].forEach((ev) =>
    vid.addEventListener(ev, () => {
      if (!VB.on && ev === "durationchange" && S.playing && S.playing.kind !== "live" && vbTotal() > 0) vbShow(true);
      if (!VB.drag) vbDraw();
    }));
})();

/* ---- subtitles ------------------------------------------------------------
   The box writes English subtitles next to the film as it prepares it. We
   read that file every few seconds and add the new lines to one text track
   (a video can't lose tracks, so the same one is reused and emptied). */
const SUBS = { track: null, url: "", seen: 0, timer: 0 };
const subsKey = () => "subs:" + (S.profile ? S.profile.id : "");
const subsWanted = () => !!LS.get(subsKey());
function subsTrack() {
  if (!SUBS.track) { SUBS.track = vid.addTextTrack("subtitles", "English", "en"); }
  return SUBS.track;
}
function subsClear() {
  const t = SUBS.track; if (!t) return;
  const mode = t.mode; t.mode = "hidden";
  while (t.cues && t.cues.length) t.removeCue(t.cues[0]);
  t.mode = mode;
}
function vttTime(x) {
  const p = x.trim().split(":").map(Number);
  return p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : p[0] * 60 + p[1];
}
async function subsPoll() {
  clearTimeout(SUBS.timer);
  if (!SUBS.url || !subsWanted()) return;
  const url = SUBS.url;
  try {
    const txt = await (await fetch(url, { cache: "no-store" })).text();
    if (SUBS.url !== url) return;
    const blocks = txt.replace(/\r/g, "").split(/\n\n+/).filter((b) => b.includes("-->"));
    const done = blocks.length > 0 && txt.endsWith("\n\n");
    const upto = done ? blocks.length : blocks.length - 1;      // the last one may still be being written
    const t = subsTrack();
    for (let i = SUBS.seen; i < upto; i++) {
      const lines = blocks[i].split("\n");
      const at = lines.findIndex((l) => l.includes("-->"));
      const [a, b] = lines[at].split("-->");
      const text = lines.slice(at + 1).join("\n").replace(/<[^>]+>/g, "").trim();
      if (text) {
        try {
          const c = new VTTCue(vttTime(a), vttTime(b.trim().split(" ")[0]), text);
          c.snapToLines = false; c.line = 82; c.align = "center";   // clear of the controls
          t.addCue(c);
        } catch (e) {}
      }
    }
    SUBS.seen = Math.max(SUBS.seen, upto);
  } catch (e) {}
  SUBS.timer = setTimeout(subsPoll, 5000);
}
function subsLoad(url) {
  SUBS.url = url; SUBS.seen = 0; clearTimeout(SUBS.timer);
  subsClear();
  const b = $("#vbSubs");
  b.hidden = !url;
  b.setAttribute("aria-pressed", url && subsWanted() ? "true" : "false");
  if (SUBS.track) SUBS.track.mode = url && subsWanted() ? "showing" : "hidden";
  if (url && subsWanted()) { subsTrack().mode = "showing"; subsPoll(); }
}
$("#vbSubs").addEventListener("click", () => {
  const on = !subsWanted();
  LS.set(subsKey(), on);
  $("#vbSubs").setAttribute("aria-pressed", on ? "true" : "false");
  subsTrack().mode = on ? "showing" : "hidden";
  if (on) subsPoll(); else clearTimeout(SUBS.timer);
  toast(on ? "Subtitles on" : "Subtitles off");
});

/* chrome: hides itself while watching, wakes on any touch */
function wake() {
  const P = $("#player");
  P.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (!P.classList.contains("guide-open") && $("#srcMenu").hidden && !vid.paused && !VB.drag) P.classList.add("idle");
  }, 3200);
}
["pointermove", "pointerdown", "keydown"].forEach((ev) => $("#player").addEventListener(ev, wake, { passive: true }));
$("#backBtn").addEventListener("click", leavePlayer);
$("#favBtn").addEventListener("click", async () => {
  const m = S.playing;
  if (!m || m.kind !== "live") return;
  const on = await toggleFav("live", { id: m.key, name: m.name, logo: m.logo, cat: m.cat });
  $("#favBtn").setAttribute("aria-pressed", on ? "true" : "false");
  toast(on ? m.name + " added to favourites" : m.name + " removed from favourites");
});

/* channel up / down and the in-player guide */
function zap(dir) {
  const list = S.liveShown.length ? S.liveShown : S.live || [];
  if (!S.playing || S.playing.kind !== "live" || !list.length) return;
  let i = list.findIndex((c) => c.key === S.playing.key);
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
  if (mgTab === "earlier") return drawEarlier();
  const g = $("#mgBody");
  const list = (S.liveShown.length ? S.liveShown : S.live || []).slice(0, 400);
  g.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const c of list) frag.appendChild(chRow(c));
  g.appendChild(frag);
  const cur = $(".ch.playing", g);
  if (cur) cur.scrollIntoView({ block: "center" });
}

/* ============================================================== search */
/* One search across channels, films and shows, from any tab. */
let searchT = null;
$("#search").addEventListener("input", () => { clearTimeout(searchT); searchT = setTimeout(runSearch, 220); });
function endSearch() {
  $("#results").hidden = true;
  $("#liveView").hidden = S.tab !== "live";
  $("#vodView").hidden = S.tab === "live";
  $("#status").hidden = true;
  if (S.tab === "live" && S.live) renderLive();
}
async function runSearch() {
  const q = $("#search").value.trim();
  if (q.length < 2 && !/^\d+$/.test(q)) return endSearch();
  const ql = q.toLowerCase();
  if (!S.live) { try { await swr(api("/api/live"), (d) => { S.live = d; }); } catch (e) {} }
  const chans = (S.live || []).filter((c) => c.name.toLowerCase().includes(ql) || String(c.num || "") === q).slice(0, 8);
  let films = [], shows = [];
  if (q.length >= 2) {
    try {
      [films, shows] = await Promise.all([
        getJSON(api("/api/vod?q=" + encodeURIComponent(q))).catch(() => []),
        getJSON(api("/api/series?q=" + encodeURIComponent(q))).catch(() => []),
      ]);
    } catch (e) {}
  }
  if ($("#search").value.trim() !== q) return;
  stopHero();
  $("#liveView").hidden = true; $("#vodView").hidden = true;
  const res = $("#results");
  res.hidden = false;
  $("#topbar").classList.add("solid");
  res.innerHTML = "";
  if (!chans.length && !films.length && !shows.length) {
    showStatus(`Nothing matches “${q}”`, "Check the spelling, or try fewer words. Channel numbers work too.");
    return;
  }
  $("#status").hidden = true;
  res.appendChild(h("h2", "", `Results for “${esc(q)}”`));
  if (chans.length) {
    res.appendChild(h("h3", "", "Channels"));
    const box = h("div", "ch-results");
    chans.forEach((c) => box.appendChild(chRow(c)));
    res.appendChild(box);
  }
  for (const [label, items] of [["Films", films.filter((i) => !isHidden(i))], ["Shows", shows.filter((i) => !isHidden(i))]]) {
    if (!items.length) continue;
    res.appendChild(h("h3", "", label));
    const grid = h("div", "grid");
    items.slice(0, 60).forEach((it) => grid.appendChild(poster(it)));
    res.appendChild(grid);
    res.lastChild.style.marginBottom = "34px";
  }
}

/* ============================================ history: back = close view */
function pushView(name) { history.pushState({ v: name }, ""); }
/* Leave the player. Uses the browser's Back when the player put itself in the
   history, and closes it directly when it didn't (a home-screen app on iPad
   can have nothing to go back to, which left Back doing nothing). */
function leavePlayer() {
  if ($("#player").hidden) return;
  if (history.state && history.state.v === "player") {
    history.back();
    setTimeout(() => { if (!$("#player").hidden) closePlayer(); }, 450);
  } else {
    closePlayer();
  }
}
window.addEventListener("popstate", () => {
  if (!$("#player").hidden) return closePlayer();
  if (!$("#sheet").hidden) return closeSheet();
});
document.addEventListener("keydown", (e) => {
  const typing = e.target.matches && e.target.matches("input, textarea");
  if (e.key === "Escape" && !$("#player").hidden) { e.preventDefault(); leavePlayer(); }
  else if (e.key === "Escape" && !$("#sheet").hidden) { e.preventDefault(); history.back(); }
  if (!$("#player").hidden && S.playing && S.playing.kind === "live" && !typing) {
    if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "ChannelUp") { e.preventDefault(); zap(-1); }
    if (e.key === "ArrowDown" || e.key === "PageDown" || e.key === "ChannelDown") { e.preventDefault(); zap(1); }
  }
  if (VB.on && !$("#player").hidden && !typing && e.target.id !== "vbTrack") {
    if (e.key === "ArrowLeft") { e.preventDefault(); seekTo(vbAbs() - 10); }
    if (e.key === "ArrowRight") { e.preventDefault(); seekTo(vbAbs() + 30); }
    if (e.key === " " && !e.target.matches("button")) { e.preventDefault(); $("#vbPlay").click(); }
  }
  if (e.key === "/" && !typing && $("#player").hidden) { e.preventDefault(); $("#search").focus(); }
});
window.addEventListener("pagehide", () => { if (S.playing) { saveProgress(); try { navigator.sendBeacon("/api/stop"); } catch (e) {} } });

/* ===================================== warm the other tabs in the background */
function prefetch() {
  const urls = [api("/api/live"), api("/api/vod_rails"), api("/api/series_rails")];
  urls.forEach((u, i) => setTimeout(() => swr(u, () => {}).catch(() => {}), 1500 + i * 1500));
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
initProfiles();
