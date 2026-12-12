#!/usr/bin/env python3
"""
cloud-tv stream proxy
---------------------
Turns an Xtream-Codes IPTV portal into a clean, same-origin HTTPS media service
a browser can play natively.

Three libraries are exposed, each with the provider's own categories:
    * Live   -> /api/live                (played as HLS via /play/<id>.m3u8)
    * Movies -> /api/vod_cats, /api/vod  (played via /movie/<id>, range-proxied)
    * Shows  -> /api/series_cats, /api/series, /api/series_info  (/episode/<id>)

Smart organisation:
    * adult / placeholder / divider junk is filtered out (see FILTERS)
    * everything stays grouped by the provider's categories + free-text search

Why a proxy at all:
    * portal is http://; the player is https:// (Caddy) -> mixed-content block.
    * live channels 302-redirect to a tokenised edge; segment paths are
      root-relative. We follow the redirect and rewrite them back through here.
    * a fresh token is issued per request, so nothing needs storing/refreshing.

Credentials come from the environment (loaded from /etc/cloud-tv/iptv.env).
Never written to the repo.
"""

import os
import re
import json
import time
import secrets
import threading
from datetime import timedelta
from urllib.parse import quote, urlsplit

import requests
from flask import (Flask, Response, request, jsonify, send_from_directory, has_request_context,
                   send_file, abort, session, redirect)

PORTAL = os.environ.get("IPTV_PORTAL", "").rstrip("/")
USER = os.environ.get("IPTV_USER", "")
PASS = os.environ.get("IPTV_PASS", "")
UA = os.environ.get("IPTV_UA", "VLC/3.0.20 LibVLC/3.0.20")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app = Flask(__name__, static_folder=None)

# ---- log-in-once auth (cookie session lasts a year) ------------------------
UI_PASS = os.environ.get("UI_PASS", "")
app.secret_key = os.environ.get("UI_SECRET") or "dev-insecure-" + secrets.token_hex(8)
app.permanent_session_lifetime = timedelta(days=365)
# /sw.js must stay reachable while signed out, or a device stuck on an old
# cached copy of the app could never fetch the update that frees it.
_OPEN = {"/login", "/healthz", "/livecheck", "/style.css", "/manifest.json", "/sw.js", "/busy"}

@app.before_request
def _auth_gate():
    if not UI_PASS:
        return  # auth disabled (e.g. behind Caddy basic auth)
    p = request.path
    if p in _OPEN or p.startswith("/icon") or p.startswith("/fonts/"):
        return
    if session.get("ok"):
        return
    if p in ("/", "/status"):
        return redirect("/login")
    # Signed-out API call: most likely an old cached copy of the app. Tell the
    # browser to drop its cached files and service worker so the next launch
    # loads the current app (and its sign-in page) from the box.
    return Response('{"error": "Please sign in again."}', status=401, mimetype="application/json",
                    headers={"Clear-Site-Data": '"cache", "storage"', "Cache-Control": "no-store"})

# ---- brute-force protection for the public sign-in page (and profile PINs) ---
import ipaddress
_fails = {}            # key -> [timestamps]
_fails_lock = threading.Lock()
FAIL_WINDOW, FAIL_MAX, FAIL_GLOBAL = 15 * 60, 5, 30

def _client_ip():
    ip = request.remote_addr or ""
    try:
        if ipaddress.ip_address(ip).is_private or ipaddress.ip_address(ip).is_loopback:
            fwd = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            if fwd:
                return fwd     # behind Caddy on the box: trust its header
    except ValueError:
        pass
    return ip

def _locked_out(kind):
    now = time.time()
    with _fails_lock:
        for k in list(_fails):
            _fails[k] = [t for t in _fails[k] if now - t < FAIL_WINDOW]
        mine = len(_fails.get(f"{kind}:{_client_ip()}", []))
        everyone = sum(len(v) for k, v in _fails.items() if k.startswith(kind + ":"))
    return mine >= FAIL_MAX or everyone >= FAIL_GLOBAL

def _note_fail(kind):
    with _fails_lock:
        _fails.setdefault(f"{kind}:{_client_ip()}", []).append(time.time())
    log.warning("failed %s attempt from %s", kind, _client_ip())

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if _locked_out("login"):
            return redirect("/login?e=2")
        if UI_PASS and secrets.compare_digest(request.form.get("password", ""), UI_PASS):
            session.permanent = True
            session["ok"] = True
            return redirect("/")
        _note_fail("login")
        time.sleep(0.8)
        return redirect("/login?e=2" if _locked_out("login") else "/login?e=1")
    return send_from_directory(STATIC_DIR, "login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

S = requests.Session()
S.headers.update({"User-Agent": UA})

# ---- upstream host allow-list (keeps /seg,/vod from being an open relay) ----
_allowed_hosts = set()
_allowed_lock = threading.Lock()

def _host(url):
    try:
        return urlsplit(url).hostname
    except Exception:
        return None

def _allow(url):
    h = _host(url)
    if h:
        with _allowed_lock:
            _allowed_hosts.add(h)

def _is_allowed(url):
    h = _host(url)
    with _allowed_lock:
        return bool(h) and h in _allowed_hosts

if _host(PORTAL):
    _allow(PORTAL)

# ---- filtering & household curation -----------------------------------------
# Tunable on the box via /etc/cloud-tv/prefs.json, e.g.:
#   {"english_only": true,
#    "hide_name": ["wwe","ufc ppv"],
#    "hide_cat":  ["sports ppv"],
#    "extra_foreign": ["catalan"],
#    "extra_kids":   ["horrid henry"]}
DEFAULT_HIDE = (
    r"\bxxx\b|adult|porn|erotic|\+18|18\+|hardcore|playboy|brazzers|\bsex\b|"
    r"onlyfans|hustler|dorcel|redlight|vixen|naked|nude"
)
DEFAULT_JUNK = (
    r"^[\W_]+$|#####|=====|\*\*\*\*|------|\bdummy\b|placeholder|"
    r"no\s*epg|^\s*vip\s*$|^\s*info\s*$|^###|test\s*channel"
)
# Foreign-language / non-English markers -> dropped when english_only is on.
FOREIGN = (
    r"\b(arabic|turk|turkish|fran[cç]ais|french|deutsch|german|espa[nñ]ol|"
    r"spanish|latino|italia|italian|portug|brasil|brazil|polski|polish|roman[ií]a|"
    r"russ|hindi|urdu|tamil|telugu|punjab|bangla|afghan|kurd|albania|shqip|greek|"
    r"dutch|neder|svensk|sverige|norsk|dansk|suomi|magyar|czech|slovak|bulgar|"
    r"serb|croat|bosn|ex-?yu|viet|thai|indones|malay|filipino|tagalog|korea|"
    r"japan|china|chinese|mandarin|cantonese|somali|amharic|farsi|persian|"
    r"hebrew|israel|pinoy|nordic|balkan|afrique|africa)\b|"
    r"^(ar|tr|fr|de|es|it|pt|pl|ro|ru|nl|se|no|dk|fi|hu|cz|sk|bg|rs|hr|gr|il|ir|"
    r"in|pk|cn|jp|kr|vn|th|id|ph|sa|ae|eg|al|ba|mk|ge|az|lt|lv|ee|ua|si|ba|me)"
    r"\s*[|:_\-]"
)
KIDS = (
    r"\b(kids|children|child|family|cartoon|animation|animated|disney|pixar|"
    r"nick|nickelodeon|cbeebies|cbbc|boomerang|junior|baby|preschool|dreamworks|"
    r"toon|peppa|bluey|paw patrol)\b"
)

def _load_prefs():
    cfg = {}
    try:
        with open("/etc/cloud-tv/prefs.json") as f:
            cfg = json.load(f)
    except Exception:
        pass
    hide = DEFAULT_HIDE
    if cfg.get("hide_name"):
        hide += "|" + "|".join(map(re.escape, cfg["hide_name"]))
    foreign = FOREIGN
    if cfg.get("extra_foreign"):
        foreign += "|" + "|".join(map(re.escape, cfg["extra_foreign"]))
    kids = KIDS
    if cfg.get("extra_kids"):
        kids += "|" + "|".join(map(re.escape, cfg["extra_kids"]))
    cat_hide = cfg.get("hide_cat", [])
    return {
        "english_only": cfg.get("english_only", True),
        "HIDE": re.compile(hide, re.I),
        "JUNK": re.compile(DEFAULT_JUNK, re.I),
        "FOREIGN": re.compile(foreign, re.I),
        "KIDS": re.compile(kids, re.I),
        "CATHIDE": re.compile("|".join(map(re.escape, cat_hide)), re.I) if cat_hide else None,
    }

P = _load_prefs()

def is_kids(name, cat=""):
    return bool(P["KIDS"].search(name or "") or P["KIDS"].search(cat or ""))

def _keep(name, cat):
    """True if this item should be shown to the household."""
    n = (name or "").strip()
    if not n:
        return False
    if P["HIDE"].search(n) or P["JUNK"].search(n) or P["HIDE"].search(cat or ""):
        return False
    if P["CATHIDE"] and (P["CATHIDE"].search(n) or P["CATHIDE"].search(cat or "")):
        return False
    if P["english_only"] and (P["FOREIGN"].search(n) or P["FOREIGN"].search(cat or "")):
        return False
    return True

def _keep_cat(name):
    n = (name or "").strip()
    if not n:
        return False
    if P["HIDE"].search(n):
        return False
    if P["CATHIDE"] and P["CATHIDE"].search(n):
        return False
    if P["english_only"] and P["FOREIGN"].search(n):
        return False
    return True

# ---- portal API + caches ----------------------------------------------------
def _api(action, **extra):
    params = {"username": USER, "password": PASS, "action": action}
    params.update(extra)
    r = S.get(f"{PORTAL}/player_api.php", params=params, timeout=30)
    r.raise_for_status()
    return r.json()

_cache = {}
_cache_lock = threading.Lock()
TTL = {"live": 600, "vod_cats": 1800, "series_cats": 1800,
       "vod": 900, "series": 900}
VOD_EXT = {}     # vod stream_id -> container_extension
EP_EXT = {}      # episode id   -> container_extension

def _cached(key, ttl, build):
    now = time.time()
    with _cache_lock:
        e = _cache.get(key)
        if e and now - e[0] < ttl:
            return e[1]
    data = build()
    with _cache_lock:
        _cache[key] = (now, data)
    return data

def _cats(action):
    out = {}
    try:
        for c in _api(action):
            out[str(c.get("category_id"))] = c.get("category_name", "Other")
    except Exception:
        pass
    return out

# ---- LIVE -------------------------------------------------------------------
def _build_live():
    """One entry per channel, Sky-numbered and ordered, junk removed; every
    provider version of a channel kept as a switchable source (best first)."""
    import channels
    cats = _cats("get_live_categories")
    cfg = _load_prefs_raw()
    return channels.build(_api("get_live_streams"), cats, _keep,
                          regions=tuple(cfg.get("regions", ("east", "anglia", "london"))),
                          uk_only=cfg.get("uk_only", True))

def _load_prefs_raw():
    try:
        with open("/etc/cloud-tv/prefs.json") as f:
            return json.load(f)
    except Exception:
        return {}

@app.route("/api/live")
def api_live():
    force = request.args.get("refresh") == "1"
    if force:
        with _cache_lock:
            _cache.pop("live", None)
    try:
        return jsonify(_gate(_cached("live", TTL["live"], _build_live)))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

# ---- MOVIES (VOD) -----------------------------------------------------------
@app.route("/api/vod_cats")
def api_vod_cats():
    def b():
        cats = _cats("get_vod_categories")
        real = [{"id": k, "name": v} for k, v in cats.items() if _keep_cat(v)]
        # smart views pinned to the front
        return [{"id": "__new__", "name": "⭐ New"},
                {"id": "__family__", "name": "👨‍👩‍👧 Family"}] + real
    try:
        return jsonify(_cached("vod_cats", TTL["vod_cats"], b))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

_T_PREFIX = re.compile(r"^\s*(?:(?:4k|uhd|fhd|hd|sd|en|eng|uk|us|multi(?:-?sub)?|vip|top|new)\s*[-|:»–]\s*)+", re.I)
_T_TAGS = re.compile(r"\s*[\[(](?:4k|uhd|fhd|hd|hevc|h\.?265|multi[- ]?sub(?:s)?|subs?|en|eng|english|dual audio)[\])]\s*", re.I)
_T_TAIL = re.compile(r"(?:\s+(?:4k|uhd|hevc|h\.?265|fhd|multi(?:-?subs?)?|dual(?:\s*audio)?|vostfr|subbed))+\s*$", re.I)

def clean_title(n):
    t = _T_TAIL.sub("", _T_TAGS.sub(" ", _T_PREFIX.sub("", n or ""))).strip(" -|")
    return re.sub(r"\s{2,}", " ", t) or (n or "").strip()

def title_key(n):
    return re.sub(r"[^a-z0-9]+", " ", clean_title(n).lower()).strip()

def _dedupe(items):
    seen, out = set(), []
    for x in items:
        k = title_key(x.get("name", ""))
        if k in seen:
            continue
        seen.add(k)
        out.append(x)
    return out

def _vod_item(s, cat=""):
    sid = s.get("stream_id")
    ext = s.get("container_extension") or "mp4"
    VOD_EXT[str(sid)] = ext
    return {"id": sid, "name": clean_title(s.get("name")),
            "logo": s.get("stream_icon") or s.get("cover") or "",
            "ext": ext, "rating": s.get("rating") or "",
            "added": s.get("added") or "", "cat": cat}

def _all_vod():
    def b():
        catmap = _cats("get_vod_categories")
        out = []
        for s in _api("get_vod_streams"):
            cat = catmap.get(str(s.get("category_id")), "")
            name = (s.get("name") or "").strip()
            if _keep(name, cat):
                out.append(_vod_item(s, cat))
        return out
    return _cached("vod:__all__", TTL["vod"], b)

# Genre rails (Netflix-style). (label, regex matched against category name)
GENRES = [
    ("Action & Adventure", r"action|adventure"),
    ("Comedy",             r"comedy"),
    ("Drama",              r"drama"),
    ("Thriller & Crime",   r"thriller|crime|myster"),
    ("Sci-Fi & Fantasy",   r"sci-?fi|science\s*fiction|fantasy"),
    ("Horror",             r"horror"),
    ("Documentary",        r"document|docu"),
    ("Animation",          r"animat"),
    ("Classics",           r"classic|retro|golden|80s|90s|vintage|old\s*school"),
]

def _rails_from(items, extra_family=True):
    rails = []
    items = _dedupe(_recent_sort(items))
    rails.append({"title": "⭐ New", "items": items[:24]})
    if extra_family:
        fam = [x for x in items if is_kids(x["name"], x.get("cat", ""))]
        if fam:
            rails.append({"title": "👨‍👩‍👧 Family", "items": _recent_sort(fam)[:24]})
    for label, pat in GENRES:
        rx = re.compile(pat, re.I)
        g = [x for x in items if rx.search(x.get("cat", ""))]
        if len(g) >= 4:
            rails.append({"title": label, "items": _recent_sort(g)[:24]})
    return [r for r in rails if r["items"]]

@app.route("/api/vod_rails")
def api_vod_rails():
    try:
        if _kids_only():
            return jsonify(_cached("vod_rails_kids", TTL["vod"],
                                   lambda: _rails_from(_gate(_all_vod()), extra_family=False)))
        return jsonify(_cached("vod_rails", TTL["vod"], lambda: _rails_from(_all_vod())))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

def _recent_sort(items):
    def key(x):
        a = x.get("added")
        try:
            return int(a)
        except Exception:
            return 0
    return sorted(items, key=key, reverse=True)

@app.route("/api/vod")
def api_vod():
    cat = request.args.get("cat", "")
    q = request.args.get("q", "").strip().lower()
    try:
        if q:
            return jsonify(_dedupe(_gate([x for x in _all_vod() if q in x["name"].lower()]))[:120])
        if cat == "__new__":
            return jsonify(_gate(_recent_sort(_all_vod()))[:150])
        if cat == "__family__":
            fam = [x for x in _all_vod() if is_kids(x["name"], x.get("cat", ""))]
            return jsonify(_recent_sort(fam)[:300])
        def b():
            kw = {"category_id": cat} if cat else {}
            out = [_vod_item(s) for s in _api("get_vod_streams", **kw)
                   if _keep((s.get("name") or "").strip(), "")]
            out.sort(key=lambda x: x["name"].lower())
            return out
        return jsonify(_gate(_cached(f"vod:{cat}", TTL["vod"], b)))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

# ---- TV SHOWS (Series) ------------------------------------------------------
@app.route("/api/series_cats")
def api_series_cats():
    def b():
        cats = _cats("get_series_categories")
        real = [{"id": k, "name": v} for k, v in cats.items() if _keep_cat(v)]
        return [{"id": "__new__", "name": "⭐ New"},
                {"id": "__family__", "name": "👨‍👩‍👧 Family"}] + real
    try:
        return jsonify(_cached("series_cats", TTL["series_cats"], b))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

def _series_item(s, cat=""):
    return {"id": s.get("series_id"), "name": clean_title(s.get("name")),
            "logo": s.get("cover") or "", "rating": s.get("rating") or "",
            "added": s.get("last_modified") or s.get("added") or "",
            "plot": (s.get("plot") or "")[:300], "cat": cat, "series": True}

def _all_series():
    def b():
        catmap = _cats("get_series_categories")
        out = []
        for s in _api("get_series"):
            cat = catmap.get(str(s.get("category_id")), "")
            name = (s.get("name") or "").strip()
            if _keep(name, cat):
                out.append(_series_item(s, cat))
        return out
    return _cached("series:__all__", TTL["series"], b)

@app.route("/api/series_rails")
def api_series_rails():
    try:
        if _kids_only():
            return jsonify(_cached("series_rails_kids", TTL["series"],
                                   lambda: _rails_from(_gate(_all_series()), extra_family=False)))
        return jsonify(_cached("series_rails", TTL["series"], lambda: _rails_from(_all_series())))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

@app.route("/api/series")
def api_series():
    cat = request.args.get("cat", "")
    q = request.args.get("q", "").strip().lower()
    try:
        if q:
            return jsonify(_dedupe(_gate([x for x in _all_series() if q in x["name"].lower()]))[:120])
        if cat == "__new__":
            return jsonify(_gate(_recent_sort(_all_series()))[:150])
        if cat == "__family__":
            fam = [x for x in _all_series() if is_kids(x["name"], x.get("cat", ""))]
            return jsonify(_recent_sort(fam)[:300])
        def b():
            kw = {"category_id": cat} if cat else {}
            out = [_series_item(s) for s in _api("get_series", **kw)
                   if _keep((s.get("name") or "").strip(), "")]
            out.sort(key=lambda x: x["name"].lower())
            return out
        return jsonify(_gate(_cached(f"series:{cat}", TTL["series"], b)))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

@app.route("/api/series_info")
def api_series_info():
    sid = request.args.get("id", "")
    if not sid.isdigit():
        abort(400)
    try:
        info = _api("get_series_info", series_id=sid)
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    seasons = []
    eps = info.get("episodes") or {}
    for snum in sorted(eps.keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        season = []
        for ep in eps[snum]:
            eid = str(ep.get("id"))
            ext = ep.get("container_extension") or "mp4"
            EP_EXT[eid] = ext
            if isinstance(ep.get("info"), dict):
                _note_media("episode", eid, ep["info"])
            season.append({"id": ep.get("id"),
                           "title": ep.get("title") or f"Episode {ep.get('episode_num')}",
                           "ext": ext, "num": ep.get("episode_num")})
        seasons.append({"season": snum, "episodes": season})
    raw = info.get("info", {}) or {}
    bd = raw.get("backdrop_path") or []
    if isinstance(bd, str):
        bd = [bd]
    meta = {"name": raw.get("name", ""),
            "plot": (raw.get("plot") or "").strip(),
            "genre": raw.get("genre", ""),
            "year": str(raw.get("releaseDate") or raw.get("release_date") or "")[:4],
            "cast": raw.get("cast", ""), "rating": raw.get("rating", ""),
            "cover": raw.get("cover", ""), "backdrop": bd[0] if bd else "",
            "trailer": _trailer(raw)}
    return jsonify({"info": raw, "meta": meta, "seasons": seasons})

def _trailer(info):
    """YouTube id from the provider's trailer field (an id or a full link)."""
    t = str((info or {}).get("youtube_trailer") or (info or {}).get("trailer") or "").strip()
    m = re.search(r"(?:v=|youtu\.be/|embed/)([\w-]{11})", t) or re.fullmatch(r"([\w-]{11})", t)
    return m.group(1) if m else ""

# ---- LIVE playback (HLS, rewritten) -----------------------------------------
import logging, subprocess, shutil, signal
log = logging.getLogger("cloudtv")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Shown on the Status page so problems can be read without a terminal.
BUILD = "2026-12-12d"
STARTED = time.time()
from collections import deque
_problems = deque(maxlen=40)

class _ProblemLog(logging.Handler):
    def emit(self, rec):
        msg = rec.getMessage()
        if rec.levelno < logging.WARNING and "cut short" not in msg:
            return
        for secret in (PASS, USER):
            if secret:
                msg = msg.replace(secret, "***")
        _problems.append({"t": int(rec.created), "msg": msg[:300]})
log.addHandler(_ProblemLog())

def _event(text):
    try:
        with open(os.path.join(os.environ.get("DATA_DIR", "/data"), "events.log"), "a") as f:
            f.write(time.strftime("%a %d %b %H:%M ") + text + "\n")
    except Exception:
        pass
_event(f"Cloud TV started (version {BUILD})")

_activity = {"t": 0.0, "fed": 0.0, "refused": 0.0}

def _active():
    _activity["t"] = time.time()

def _fed():
    """The provider just sent us picture: this box is the one using the plan."""
    _activity["fed"] = time.time()

def _refused(code):
    """The provider turned a stream request away (not 'not found')."""
    if code and code != 404:
        _activity["refused"] = time.time()

@app.route("/busy")
def busy():
    """For the box's own updater: is anyone watching? Not reachable through Caddy."""
    if request.headers.get("X-Forwarded-For"):
        abort(404)
    running = any(j["proc"].poll() is None for j in _jobs.values())
    return jsonify({"busy": running or time.time() - _activity["t"] < 90})

class Upstream(Exception):
    """Provider refused or sent nothing playable. reason: offline|refused|unreachable"""
    def __init__(self, code, reason):
        super().__init__(f"{reason} ({code})")
        self.code, self.reason = code, reason

def _rewrite(text, base):
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            if 'URI="' in line:
                pre, rest = line.split('URI="', 1)
                uri, post = rest.split('"', 1)
                au = requests.compat.urljoin(base, uri); _allow(au)
                line = f'{pre}URI="/seg?u={quote(au, safe="")}"{post}'
            lines.append(line); continue
        au = requests.compat.urljoin(base, s); _allow(au)
        if au.split("?", 1)[0].lower().endswith(".m3u8"):
            lines.append(f"/play/raw.m3u8?u={quote(au, safe='')}")
        else:
            lines.append(f"/seg?u={quote(au, safe='')}")
    return "\n".join(lines) + "\n"

def _manifest(url):
    try:
        r = S.get(url, timeout=20, allow_redirects=True)
    except Exception:
        raise Upstream(0, "unreachable")
    if r.status_code != 200:
        _refused(r.status_code)
        raise Upstream(r.status_code, "refused")
    txt = r.text
    # some dead channels answer 200 with "Cannot read /home/.../123_.m3u8"
    if not txt.lstrip().startswith("#EXTM3U") or "#EXTINF" not in txt and "#EXT-X-STREAM-INF" not in txt:
        raise Upstream(r.status_code, "offline")
    _allow(r.url)
    return _rewrite(txt, r.url)

def _hls_fail(e, what):
    reason = e.reason if isinstance(e, Upstream) else "unreachable"
    code = e.code if isinstance(e, Upstream) else 0
    log.warning("playback %s failed: %s (%s)", what, reason, code)
    return Response("#EXTM3U\n", status=502, mimetype="application/vnd.apple.mpegurl",
                    headers={"X-Reason": reason, "X-Upstream": str(code), "Cache-Control": "no-store"})

# Versions of channels that didn't work recently, shared by every device, so
# nobody waits for a dead version again: the app starts on a working one.
_src_bad = {}          # stream id -> when it last failed
SRC_BAD_FOR = 6 * 3600

def _mark_src(stream_id, ok):
    if ok:
        _src_bad.pop(int(stream_id), None)
    else:
        _src_bad[int(stream_id)] = time.time()

@app.route("/api/srcbad", methods=["GET", "POST"])
def api_srcbad():
    if request.method == "POST":           # the app saw no picture from this version
        sid = request.args.get("id", "")
        if sid.isdigit():
            _mark_src(sid, False)
        return jsonify({"ok": True})
    now = time.time()
    return jsonify([k for k, t in list(_src_bad.items()) if now - t < SRC_BAD_FOR])

@app.route("/play/<int:stream_id>.m3u8")
def play(stream_id):
    _stop_all()   # this device's previous film stops; other devices are left alone
    url = f"{PORTAL}/live/{quote(USER, safe='')}/{quote(PASS, safe='')}/{stream_id}.m3u8"
    try:
        body = _manifest(url)
        _mark_src(stream_id, True)
        return Response(body, mimetype="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-store"})
    except Exception as e:
        if isinstance(e, Upstream) and e.reason != "refused":   # off air / not found, not "plan busy"
            _mark_src(stream_id, False)
        return _hls_fail(e, f"live {stream_id}")

@app.route("/play/raw.m3u8")
def play_raw():
    u = request.args.get("u", "")
    if not u or not _is_allowed(u):
        abort(403)
    try:
        return Response(_manifest(u), mimetype="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-store"})
    except Exception as e:
        return _hls_fail(e, "sub-playlist")

@app.route("/seg")
def seg():
    _active()
    u = request.args.get("u", "")
    if not u or not _is_allowed(u):
        abort(403)
    try:
        up = S.get(u, timeout=25, stream=True, allow_redirects=True)
    except Exception:
        return Response(b"", status=502, headers={"X-Reason": "unreachable"})
    if up.status_code >= 400:
        up.close()
        _refused(up.status_code)
        return Response(b"", status=502, headers={"X-Reason": "refused", "X-Upstream": str(up.status_code)})
    ct = up.headers.get("Content-Type", "video/mp2t")
    def gen():
        try:
            for c in up.iter_content(65536):
                if c:
                    _fed()
                    yield c
        finally:
            up.close()
    return Response(gen(), mimetype=ct,
                    headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})

# ---- account: how many streams the plan allows / has in use ------------------
@app.route("/api/account")
def api_account():
    """How many streams the plan allows and has open, plus what this box knows:
    mine    - this box had picture flowing in the last 75 s (so a 'full' plan is
              most likely our own previous channel still being let go)
    refused - the provider turned a request away in the last 25 s"""
    def b():
        r = S.get(f"{PORTAL}/player_api.php", params={"username": USER, "password": PASS}, timeout=15)
        ui = (r.json() or {}).get("user_info", {})
        num = lambda v: int(v) if str(v).isdigit() else None
        return {"max": num(ui.get("max_connections")), "active": num(ui.get("active_cons")),
                "status": ui.get("status"), "exp": ui.get("exp_date")}
    try:
        d = dict(b() if request.args.get("fresh") else _cached("account", 15, b))
    except Exception:
        d = {}
    now = time.time()
    running = any(j["proc"].poll() is None for j in _jobs.values())
    d["mine"] = running or now - _activity["fed"] < 75
    d["refused"] = now - _activity["refused"] < 25
    me = _devs.get(_device())
    d["stopped"] = bool(me) and me["started"] < _KICK["t"]
    return jsonify(d)

# ---- devices: who is playing, and "Stop everything" ---------------------------
_KICK = {"t": 0.0}
_devs = {}            # device id -> {"seen": t, "started": t, "ua": label}
_START_RE = re.compile(r"^/(play/\d+\.m3u8|api/vodplay|api/catchup)$")
_FLOW_RE = re.compile(r"^/(play/raw\.m3u8|seg|vod/|movie/|episode/)")

def _ua_label():
    ua = request.headers.get("User-Agent", "")
    for k, name in (("Tesla", "Tesla"), ("QtCarBrowser", "Tesla"), ("iPad", "iPad"), ("iPhone", "iPhone"),
                    ("Android", "Android"), ("Macintosh", "Mac or iPad"), ("Windows", "Windows PC"),
                    ("CrOS", "Chromebook"), ("Linux", "Computer")):
        if k in ua:
            return name
    return "Browser"

@app.before_request
def _device_gate():
    p = request.path
    starting, flowing = bool(_START_RE.match(p)), bool(_FLOW_RE.match(p))
    if not (starting or flowing):
        return
    d = _devs.setdefault(_device(), {"seen": 0, "started": 0, "ua": ""})
    d["ua"] = _ua_label()
    if starting:
        d["started"] = time.time()
    elif d["started"] < _KICK["t"]:
        # this device was playing when "Stop everything" was pressed
        return Response(b"", status=410, headers={"X-Reason": "stopped", "Cache-Control": "no-store"})
    d["seen"] = time.time()

def _playing_devices():
    now = time.time()
    return [{"name": d["ua"], "ago": int(now - d["seen"])} for d in _devs.values()
            if now - d["seen"] < 45 and d["started"] >= _KICK["t"]]

@app.route("/api/stop_everything", methods=["POST"])
def api_stop_everything():
    _KICK["t"] = time.time()
    with _jobs_lock:
        for key, j in list(_jobs.items()):
            if j["proc"].poll() is None:
                try:
                    os.killpg(j["proc"].pid, signal.SIGTERM)
                except Exception:
                    pass
            _jobs.pop(key, None)
    _activity["t"] = _activity["fed"] = 0.0
    _event("Stopped everything playing (from the Status page)")
    return jsonify({"ok": True})

# ---- Status page: what the box is doing, readable from any device -------------
@app.route("/status")
def status_page():
    return send_from_directory(STATIC_DIR, "status.html")

def _box_busy():
    running = any(j["proc"].poll() is None for j in _jobs.values())
    return running or time.time() - _activity["t"] < 90

@app.route("/api/status")
def api_status():
    out = {"build": BUILD, "up": int(time.time() - STARTED), "now": int(time.time()),
           "busy": _box_busy(), "devices": _playing_devices(), "problems": list(_problems)[-15:][::-1]}
    try:
        r = S.get(f"{PORTAL}/player_api.php", params={"username": USER, "password": PASS}, timeout=12)
        ui = (r.json() or {}).get("user_info", {})
        out["plan"] = {"max": ui.get("max_connections"), "active": ui.get("active_cons"),
                       "status": ui.get("status"), "exp": ui.get("exp_date")}
    except Exception as e:
        out["plan"] = {"error": "Your TV service didn't answer"}
    try:   # gluetun's control server shares this network namespace
        j = requests.get("http://127.0.0.1:8000/v1/publicip/ip", timeout=4).json()
        out["vpn"] = {"ip": j.get("public_ip", ""), "where": ", ".join(x for x in (j.get("city"), j.get("country")) if x)}
    except Exception:
        out["vpn"] = {}
    try:   # written by the box's updater
        u = json.load(open(os.path.join(os.environ.get("DATA_DIR", "/data"), "update.json")))
        out["update"] = {"ready": u.get("ready"), "running": u.get("running"),
                         "waiting": bool(u.get("ready")) and u.get("ready") != u.get("running"),
                         "checked": u.get("checked"),
                         "asked": os.path.exists(os.path.join(os.environ.get("DATA_DIR", "/data"), "update-now"))}
    except Exception:
        out["update"] = {}
    try:
        lines = open(os.path.join(os.environ.get("DATA_DIR", "/data"), "events.log")).read().splitlines()
        out["events"] = lines[-15:][::-1]
    except Exception:
        out["events"] = []
    return jsonify(out)

@app.route("/api/update_now", methods=["POST"])
def api_update_now():
    """Ask the box to install a waiting update on its next check (within 5
    minutes), even if something is playing."""
    try:
        open(os.path.join(os.environ.get("DATA_DIR", "/data"), "update-now"), "w").write(str(int(time.time())))
        _event("Update requested from the Status page")
        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False}), 500

@app.route("/api/speedtest", methods=["POST"])
def api_speedtest():
    """Download part of a film through the VPN for a few seconds. Skipped while
    anyone is watching: the plan only allows one stream."""
    if _box_busy():
        return jsonify({"busy": True})
    try:
        vid = next(x["id"] for x in _all_vod() if x.get("id"))
        url, _ = _vod_url("movie", str(vid))
        got, t0 = 0, time.time()
        with S.get(url, stream=True, timeout=15, headers={"Range": "bytes=0-"}) as r:
            if r.status_code >= 400:
                _refused(r.status_code)
                return jsonify({"error": f"Your TV service refused the test ({r.status_code})"})
            for c in r.iter_content(262144):
                got += len(c)
                if time.time() - t0 > 8 or got > 60 * 1024 * 1024:
                    break
        secs = max(0.01, time.time() - t0)
        return jsonify({"mbps": round(got * 8 / secs / 1e6, 1), "mb": round(got / 1e6, 1), "secs": round(secs, 1)})
    except Exception as e:
        return jsonify({"error": "The test couldn't reach your TV service"})

# ---- films & episodes ---------------------------------------------------------
# Browsers (iPad especially) can't play .mkv/.avi, and Chrome/Tesla can't play
# AC-3/DTS audio. Those are repackaged on the box: video copied untouched (no
# re-encode, faster than real time), audio converted to AAC, served as HLS.
# MP4s with friendly codecs play directly with full seeking.
DIRECT_EXT = {"mp4", "m4v", "mov"}
REMUX_DIR = os.path.join(os.environ.get("DATA_DIR", "/data"), "remux")
REMUX_MAX_BYTES = int(os.environ.get("REMUX_MAX_GB", "15")) * 1024 ** 3
_jobs = {}
_jobs_lock = threading.Lock()
MEDIA = {}   # "movie:ID"/"episode:ID" -> {"v","a","dur", + probe results}
_MEDIA_FILE = os.path.join(os.environ.get("DATA_DIR", "/data"), "media.json")
try:
    MEDIA.update(json.load(open(_MEDIA_FILE)))
except Exception:
    pass
_media_lock = threading.Lock()
_probing = {}   # key -> Event, so a film is never inspected twice at once

def _save_media():
    try:
        with _media_lock:
            data = json.dumps(dict(list(MEDIA.items())[-5000:]))
        tmp = _MEDIA_FILE + ".tmp"
        open(tmp, "w").write(data)
        os.replace(tmp, _MEDIA_FILE)
    except Exception:
        pass

def _movie_ext(vid):
    ext = VOD_EXT.get(str(vid))
    if not ext:
        try:
            info = _api("get_vod_info", vod_id=vid)
            ext = (info.get("movie_data", {}) or {}).get("container_extension") or "mp4"
            VOD_EXT[str(vid)] = ext
            _note_media("movie", vid, info.get("info") or {})
        except Exception:
            ext = "mp4"
    return ext

def _vod_url(kind, vid):
    if kind == "movie":
        ext = _movie_ext(vid)
        return f"{PORTAL}/movie/{quote(USER, safe='')}/{quote(PASS, safe='')}/{vid}.{ext}", ext
    ext = EP_EXT.get(str(vid), "mp4")
    return f"{PORTAL}/series/{quote(USER, safe='')}/{quote(PASS, safe='')}/{vid}.{ext}", ext

def _note_media(kind, vid, info):
    """Xtream info blocks carry codec + duration, saving a probe connection."""
    v = ((info.get("video") or {}).get("codec_name") or "").lower() if isinstance(info.get("video"), dict) else ""
    a = ((info.get("audio") or {}).get("codec_name") or "").lower() if isinstance(info.get("audio"), dict) else ""
    try:
        dur = float(info.get("duration_secs") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    if v or a or dur:
        k = f"{kind}:{vid}"
        old = MEDIA.get(k) or {}
        # never throw away what inspecting the file taught us (audio track etc.)
        MEDIA[k] = {**{"v": v, "a": a, "dur": dur}, **{x: y for x, y in old.items() if y not in ("", None, 0, 0.0)}}

def _probe(url):
    """Read the file's tracks (one short connection). Picks the English audio
    track, avoiding commentary / audio-description tracks."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-user_agent", UA,
                              "-show_entries", "format=duration:stream=index,codec_type,codec_name:stream_tags=language,title:stream_disposition=forced,hearing_impaired",
                              "-of", "json", url], capture_output=True, timeout=30)
        err = (out.stderr or b"").decode("utf-8", "replace")
        m = re.search(r"Server returned (\d{3})|HTTP error (\d{3})", err)
        if m:
            _refused(int(m.group(1) or m.group(2)))
        j = json.loads(out.stdout or b"{}")
    except Exception:
        return {"v": "", "a": "", "dur": 0.0}
    st = j.get("streams", [])
    auds = [x for x in st if x.get("codec_type") == "audio"]
    def score(x):
        t = {k.lower(): str(v).lower() for k, v in (x.get("tags") or {}).items()}
        lang, title = t.get("language", ""), t.get("title", "")
        english = lang in ("eng", "en", "english") or "english" in title
        extra = any(w in title for w in ("commentary", "description", "descriptive", " ad", "narrat"))
        return (0 if english else 1 if lang in ("", "und") else 2, 1 if extra else 0, x.get("index", 99))
    pick = sorted(auds, key=score)[0] if auds else None
    # English subtitles, if any are text (picture-based ones can't be shown in a browser)
    TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")
    def sscore(x):
        t = {k.lower(): str(v).lower() for k, v in (x.get("tags") or {}).items()}
        dp = x.get("disposition") or {}
        forced = dp.get("forced") == 1 or "forced" in t.get("title", "")
        sdh = dp.get("hearing_impaired") == 1 or "sdh" in t.get("title", "")
        return (1 if forced else 0, 1 if sdh else 0, x.get("index", 99))
    subs = [x for x in st if x.get("codec_type") == "subtitle" and x.get("codec_name") in TEXT_SUBS
            and ((x.get("tags") or {}).get("language", "").lower() in ("eng", "en", "english")
                 or "english" in str((x.get("tags") or {}).get("title", "")).lower())]
    spick = sorted(subs, key=sscore)[0] if subs else None
    return {"v": next((x.get("codec_name", "") for x in st if x.get("codec_type") == "video"), ""),
            "sidx": spick.get("index") if spick else None,
            "a": pick.get("codec_name", "") if pick else "",
            "aidx": pick.get("index") if pick else None,
            "langs": [((x.get("tags") or {}).get("language") or "?") for x in auds],
            "dur": float((j.get("format") or {}).get("duration") or 0), "probed": True}

def _media(kind, vid, url, tracks=False):
    k = f"{kind}:{vid}"
    m = MEDIA.get(k) or {}
    if m.get("v") and (not tracks or (m.get("probed") and "sidx" in m)):
        return m
    ev = _probing.get(k)
    if ev:                                  # being inspected already (e.g. on opening its page)
        ev.wait(35)
        m = MEDIA.get(k) or {}
        if m.get("v") and (not tracks or (m.get("probed") and "sidx" in m)):
            return m
    ev = _probing[k] = threading.Event()
    try:
        pr = _probe(url)
        m = MEDIA.get(k) or {}
        if pr.get("v") or pr.get("probed"):
            m = {**m, **{k2: v2 for k2, v2 in pr.items() if v2 not in ("", None, 0.0) or k2 in ("aidx", "sidx", "probed")}}
            if not m.get("dur"):
                m["dur"] = pr.get("dur", 0)
            MEDIA[k] = m
            _save_media()
        return m
    finally:
        ev.set()
        _probing.pop(k, None)

def _device():
    """Which device is asking (a random id the app keeps in a cookie)."""
    try:
        return request.cookies.get("ctdev", "")[:40] if has_request_context() else ""
    except Exception:
        return ""

def _stop_all(keep=None):
    """Free the plan for a new stream from THIS device: stop this device's own
    copies, plus any nobody has fetched for 20 s (a device that went away).
    Another device's film that is still being watched is left alone; if the
    plan has no room, the provider turns the new stream away and the app says
    the plan is in use somewhere else."""
    me, now = _device(), time.time()
    with _jobs_lock:
        for key, j in list(_jobs.items()):
            if key == keep:
                continue
            mine = not me or not j.get("dev") or j.get("dev") == me
            if not mine and now - j["last"] < 20 and j["proc"].poll() is None:
                continue
            p = j["proc"]
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except Exception:
                    pass
                log.info("stopped remux %s", key)
            _jobs.pop(key, None)

def _touch(d):
    try:
        os.utime(d, None)
    except Exception:
        pass

def _remux(kind, vid, start, url, m, subs=True):
    prefix = {"movie": "movie", "episode": "ep", "ts": "ts"}[kind]
    key = f"{prefix}-{int(vid)}-{int(start)}"
    d = os.path.join(REMUX_DIR, key)
    idx = os.path.join(d, "index.m3u8")
    _stop_all(keep=key)
    with _jobs_lock:
        j = _jobs.get(key)
        if j and j["proc"].poll() is None:
            j["last"] = time.time(); _touch(d)
            return key, d
        if _complete(d):
            _touch(d)
            return key, d                # already fully repackaged
        shutil.rmtree(d, ignore_errors=True)   # a cut-short copy is never reused
        os.makedirs(d, exist_ok=True)
        hevc = m.get("v") in ("hevc", "h265")
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
               "-user_agent", UA, "-reconnect", "1", "-reconnect_streamed", "1",
               "-reconnect_on_network_error", "1", "-reconnect_on_http_error", "403,429,5xx",
               "-reconnect_delay_max", "20", "-rw_timeout", "30000000"]
        if start > 0 and kind != "ts":           # catch-up URLs already start at the programme
            # start sound and picture from the same keyframe (no silent start)
            cmd += ["-ss", str(int(start)), "-noaccurate_seek"]
        amap = f"0:{m['aidx']}" if isinstance(m.get("aidx"), int) else "0:a:0?"
        cmd += ["-i", url, "-map", "0:v:0", "-map", amap, "-c:v", "copy"]
        if hevc:
            cmd += ["-tag:v", "hvc1"]
        # Always rebuild the sound as one continuous track. Many files have tiny
        # gaps in their soundtrack; copied as-is, each gap pulls the sound a
        # little further ahead of the picture. aresample fills/trims to match.
        cmd += ["-c:a", "aac", "-ac", "2", "-b:a", "192k", "-af", "aresample=async=1"]
        cmd += ["-sn", "-dn", "-f", "hls", "-hls_time", "6", "-hls_list_size", "0",
                "-hls_playlist_type", "event", "-hls_segment_type", "fmp4",
                "-hls_fmp4_init_filename", "init.mp4",
                "-hls_segment_filename", os.path.join(d, "seg%05d.m4s"),
                "-hls_flags", "independent_segments+temp_file", idx]
        if subs and isinstance(m.get("sidx"), int) and kind != "ts":
            # English subtitles written alongside, as they arrive (same start point,
            # so they line up with the picture)
            cmd += ["-map", f"0:{m['sidx']}", "-c:s", "webvtt", "-flush_packets", "1",
                    "-f", "webvtt", os.path.join(d, "subs.vtt")]
        errlog = open(os.path.join(d, "ffmpeg.log"), "wb")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errlog, start_new_session=True)
        _jobs[key] = {"proc": proc, "dir": d, "last": time.time(), "dev": _device(), "t0": time.time()}
        expect = 0.0 if kind == "ts" else max(0.0, float(m.get("dur") or 0) - start)
        threading.Thread(target=_finish, args=(key, d, proc, expect), daemon=True).start()
        log.info("remux start %s (video %s, audio %s track %s of %s, from %ss)", key, m.get("v") or "?", m.get("a") or "?", m.get("aidx"), m.get("langs"), int(start))
    return key, d

def _made(d):
    """Seconds of picture repackaged so far."""
    try:
        return sum(float(x) for x in re.findall(r"#EXTINF:([\d.]+)", open(os.path.join(d, "index.m3u8")).read()))
    except Exception:
        return 0.0

def _complete(d):
    return os.path.exists(os.path.join(d, "done"))

def _finish(key, d, proc, expect):
    """Mark a copy complete only if ffmpeg finished cleanly AND it covers the
    whole title. A copy cut short by a dropped connection would otherwise be
    reused later and stop part-way through."""
    rc = proc.wait()
    got = _made(d)
    ok = rc == 0 and (not expect or got >= expect - 60)
    if ok:
        try:
            open(os.path.join(d, "done"), "w").write(f"{got:.0f}")
        except Exception:
            pass
    log.info("remux %s ended rc=%s with %.0fs of %.0fs%s", key, rc, got, expect, "" if ok else " (cut short)")

def _wait_ready(key, d, timeout=30):
    """Ready once there's a little picture in hand (2 segments, ~12 s), so a
    slow TV service doesn't make playback stop again straight away."""
    idx = os.path.join(d, "index.m3u8")
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            n = open(idx).read().count("#EXTINF")
            if n >= 2 or (n >= 1 and time.time() - t0 > 12):
                return True
        except Exception:
            pass
        j = _jobs.get(key)
        if j and j["proc"].poll() is not None:
            try:
                return "#EXTINF" in open(idx).read()
            except Exception:
                return False
        time.sleep(0.4)
    return False

@app.route("/api/prepare", methods=["POST"])
def api_prepare():
    """Opening a film's page: inspect the file now (one short connection), so
    pressing Play goes straight to fetching it. Skipped while anything plays:
    the plan only has room for one stream."""
    kind = "movie" if request.args.get("kind") == "movie" else "episode"
    vid = request.args.get("id", "")
    if not vid.isdigit() or _box_busy():
        return jsonify({"ok": False})
    k = f"{kind}:{vid}"
    m = MEDIA.get(k) or {}
    if (m.get("probed") and "sidx" in m) or k in _probing:
        return jsonify({"ok": True})
    try:
        url, ext = _vod_url(kind, vid)
    except Exception:
        return jsonify({"ok": False})
    if ext.lower() in DIRECT_EXT and m.get("v") in ("h264", "avc", "avc1") and m.get("a") in ("aac", "mp3"):
        return jsonify({"ok": True})                      # plays directly; nothing to inspect
    threading.Thread(target=_media, args=(kind, vid, url, True), daemon=True).start()
    return jsonify({"ok": True})

@app.route("/api/vodstate")
def api_vodstate():
    """How far the box has got preparing a film, and how fast (seconds of
    picture per second). The app uses this to wait sensibly instead of
    restarting a film that is still coming in."""
    key = request.args.get("key", "")
    if not _KEY_RE.match(key):
        return jsonify({}), 400
    d = os.path.join(REMUX_DIR, key)
    j = _jobs.get(key)
    running = bool(j) and j["proc"].poll() is None
    made = _made(d)
    rate = made / max(1.0, time.time() - j["t0"]) if j and j.get("t0") else 0
    return jsonify({"running": running, "done": _complete(d), "made": round(made, 1), "rate": round(rate, 2)})

@app.route("/api/vodplay")
def api_vodplay():
    """Decide how a film/episode plays on this device; start repackaging if needed."""
    kind = "movie" if request.args.get("kind") == "movie" else "episode"
    vid = request.args.get("id", "")
    if not vid.isdigit():
        abort(400)
    try:
        start = max(0, int(float(request.args.get("start", "0") or 0)))
    except ValueError:
        start = 0
    apple = request.args.get("hevc") == "1"     # Safari can decode HEVC and Dolby audio
    series = request.args.get("series", "")
    if kind == "episode" and vid not in EP_EXT and series.isdigit():
        try:   # e.g. resuming from Continue watching after a restart: learn this episode's file type
            for eps in (_api("get_series_info", series_id=series).get("episodes") or {}).values():
                for ep in eps:
                    EP_EXT[str(ep.get("id"))] = ep.get("container_extension") or "mp4"
                    if isinstance(ep.get("info"), dict):
                        _note_media("episode", str(ep.get("id")), ep["info"])
        except Exception:
            pass
    url, ext = _vod_url(kind, vid)
    m = _media(kind, vid, url)
    v, a = m.get("v", ""), m.get("a", "")
    direct_codecs = (v in ("", "h264", "avc", "avc1") or (apple and v in ("hevc", "h265"))) and \
                    (a in ("", "aac", "mp3") or (apple and a in ("ac3", "eac3")))
    if ext.lower() in DIRECT_EXT and direct_codecs:
        _stop_all()
        return jsonify({"mode": "direct", "url": f"/{'movie' if kind == 'movie' else 'episode'}/{vid}",
                        "duration": m.get("dur", 0), "offset": 0})
    hint = "hevc" if v in ("hevc", "h265") and not apple else ""
    m = _media(kind, vid, url, tracks=True)     # which audio track is English?
    v, a = m.get("v", v), m.get("a", a)
    if start > 0:   # already fully repackaged from the beginning? reuse it and seek
        full = f"{'movie' if kind == 'movie' else 'ep'}-{int(vid)}-0"
        if _complete(os.path.join(REMUX_DIR, full)):
            _stop_all()
            _touch(os.path.join(REMUX_DIR, full))
            return jsonify({"mode": "hls", "url": f"/vod/{full}/index.m3u8", "offset": 0,
                            "seek": start, "duration": m.get("dur", 0), "hint": hint,
                            "subs": f"/vod/{full}/subs.vtt" if os.path.exists(os.path.join(REMUX_DIR, full, "subs.vtt")) else ""})
    if start > 0:   # the copy starts at the keyframe before this, so aim a little early
        start = max(0, start - 3)
    for attempt in (1, 2):
        key, d = _remux(kind, vid, start, url, m, subs=(attempt == 1))   # a bad subtitle track never stops a film
        if _wait_ready(key, d, timeout=35 if attempt == 1 else 45):
            break
        try:
            tail = open(os.path.join(d, "ffmpeg.log"), "rb").read()[-300:].decode(errors="ignore")
        except Exception:
            tail = ""
        log.warning("remux %s produced nothing (try %d): %s", key, attempt, tail.replace(PASS, "***") if PASS else tail)
        _stop_all()
        shutil.rmtree(d, ignore_errors=True)
        if attempt == 2:
            return jsonify({"error": "This title won't start right now.", "reason": "offline"}), 502
        time.sleep(4)      # give your TV service a moment to let go of the last request
    return jsonify({"mode": "hls", "url": f"/vod/{key}/index.m3u8", "offset": start,
                    "duration": m.get("dur", 0), "hint": hint,
                    "subs": f"/vod/{key}/subs.vtt" if os.path.exists(os.path.join(d, "subs.vtt")) else ""})

_KEY_RE = re.compile(r"^(movie|ep|ts)-\d+-\d+$")
_FILE_RE = re.compile(r"^(init\.mp4|seg\d{5}\.m4s|subs\.vtt)$")

@app.route("/vod/<key>/index.m3u8")
def vod_index(key):
    if not _KEY_RE.match(key):
        abort(404)
    d = os.path.join(REMUX_DIR, key)
    try:
        txt = open(os.path.join(d, "index.m3u8")).read()
    except Exception:
        abort(404)
    j = _jobs.get(key)
    if j:
        j["last"] = time.time()
    _touch(d)
    # start at the beginning of what we've made, not the "live edge"
    if "#EXT-X-START" not in txt:
        txt = txt.replace("#EXTM3U", "#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES", 1)
    return Response(txt, mimetype="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})

@app.route("/vod/<key>/<fname>")
def vod_file(key, fname):
    _active()
    if not _KEY_RE.match(key) or not _FILE_RE.match(fname):
        abort(404)
    path = os.path.join(REMUX_DIR, key, fname)
    if not os.path.exists(path):
        abort(404)
    j = _jobs.get(key)
    if j:
        j["last"] = time.time()
    if fname == "subs.vtt":          # still growing while the film is prepared
        r = send_file(path, mimetype="text/vtt", max_age=0, conditional=False)
        r.headers["Cache-Control"] = "no-store"
        return r
    return send_file(path, mimetype="video/mp4" if fname.endswith(".mp4") else "video/iso.segment",
                     max_age=3600, conditional=True)

# ---- catch-up / start over (for channels the provider records) --------------
def _server_tz():
    def b():
        r = S.get(f"{PORTAL}/player_api.php", params={"username": USER, "password": PASS}, timeout=15)
        return ((r.json() or {}).get("server_info") or {}).get("timezone") or "Europe/London"
    try:
        return _cached("server_tz", 86400, b)
    except Exception:
        return "Europe/London"

@app.route("/api/schedule")
def api_schedule():
    """Earlier programmes on a recorded channel, newest first."""
    sid = request.args.get("id", "")
    if not sid.isdigit():
        abort(400)
    def b():
        d = _api("get_simple_data_table", stream_id=sid) or {}
        out = []
        for e in d.get("epg_listings") or []:
            try:
                st, en = int(e.get("start_timestamp") or 0), int(e.get("stop_timestamp") or 0)
            except (TypeError, ValueError):
                continue
            out.append({"title": _b64(e.get("title", "")).strip(), "start": st, "end": en,
                        "archive": str(e.get("has_archive", "0")) == "1"})
        return out
    try:
        items = _cached(f"sched:{sid}", 600, b)
    except Exception:
        return jsonify([])
    now = time.time()
    past = [x for x in items if x["end"] <= now + 1 and x["start"] < now and (x["archive"] or x["end"] > now - 7 * 86400)]
    return jsonify(sorted(past, key=lambda x: -x["start"])[:80])

@app.route("/api/catchup")
def api_catchup():
    sid, start, end = request.args.get("id", ""), request.args.get("start", ""), request.args.get("end", "")
    if not (sid.isdigit() and start.isdigit() and end.isdigit()):
        abort(400)
    start, end = int(start), int(end)
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(_server_tz())
    except Exception:
        tz = None
    when = datetime.fromtimestamp(start, tz).strftime("%Y-%m-%d:%H-%M")
    mins = max(1, int((min(end, time.time()) - start) // 60) + 2)
    url = f"{PORTAL}/timeshift/{quote(USER, safe='')}/{quote(PASS, safe='')}/{mins}/{when}/{sid}.ts"
    m = MEDIA.get(f"ts:{sid}:{start}") or _probe(url)
    MEDIA[f"ts:{sid}:{start}"] = m
    if not m.get("v"):
        log.warning("catch-up %s at %s not available", sid, when)
        return jsonify({"error": "This programme isn’t available to catch up.", "reason": "offline"}), 502
    key, d = _remux("ts", sid, start, url, m)
    if not _wait_ready(key, d):
        _stop_all()
        return jsonify({"error": "This programme isn’t available to catch up.", "reason": "offline"}), 502
    return jsonify({"mode": "hls", "url": f"/vod/{key}/index.m3u8", "offset": 0, "duration": end - start})

@app.route("/api/stop", methods=["POST", "GET"])
def api_stop():
    _stop_all()
    return ("", 204)

def _janitor():
    while True:
        time.sleep(30)
        try:
            now = time.time()
            with _jobs_lock:
                for key, j in list(_jobs.items()):
                    if j["proc"].poll() is None and now - j["last"] > 150:
                        try:
                            os.killpg(j["proc"].pid, signal.SIGTERM)
                        except Exception:
                            pass
                        _jobs.pop(key, None)
                        log.info("remux %s idle, stopped", key)
                active = {j["dir"] for j in _jobs.values()}
            if not os.path.isdir(REMUX_DIR):
                continue
            dirs = []
            for n in os.listdir(REMUX_DIR):
                p = os.path.join(REMUX_DIR, n)
                if not os.path.isdir(p) or p in active:
                    continue
                size = sum(os.path.getsize(os.path.join(p, f)) for f in os.listdir(p))
                dirs.append((os.path.getmtime(p), size, p))
            dirs.sort()
            total = sum(x[1] for x in dirs)
            for mt, size, p in dirs:
                if now - mt > 12 * 3600 or total > REMUX_MAX_BYTES:
                    shutil.rmtree(p, ignore_errors=True)
                    total -= size
        except Exception as e:
            log.warning("janitor: %s", e)

threading.Thread(target=_janitor, daemon=True).start()

# direct play (MP4 with friendly codecs) keeps native seeking via Range
def _range_proxy(url, what):
    _active()
    _allow(url)
    fwd = {}
    if request.headers.get("Range"):
        fwd["Range"] = request.headers["Range"]
    try:
        up = S.get(url, headers=fwd, timeout=30, stream=True, allow_redirects=True)
    except Exception:
        log.warning("direct %s unreachable", what)
        return Response(b"", status=502, headers={"X-Reason": "unreachable"})
    if up.status_code >= 400:
        up.close()
        log.warning("direct %s refused (%s)", what, up.status_code)
        _refused(up.status_code)
        return Response(b"", status=502, headers={"X-Reason": "refused", "X-Upstream": str(up.status_code)})
    ct = up.headers.get("Content-Type", "video/mp4")
    if ct.startswith("text/") or ct == "application/octet-stream":
        ct = "video/mp4"
    hdrs = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    for h in ("Content-Range", "Content-Length"):
        if h in up.headers:
            hdrs[h] = up.headers[h]
    def gen():
        try:
            for c in up.iter_content(131072):
                if c:
                    _fed()
                    yield c
        finally:
            up.close()
    return Response(gen(), status=up.status_code, mimetype=ct, headers=hdrs)

@app.route("/movie/<int:vid>")
def movie(vid):
    _stop_all()
    url, _ = _vod_url("movie", vid)
    return _range_proxy(url, f"movie {vid}")

@app.route("/episode/<int:eid>")
def episode(eid):
    _stop_all()
    url, _ = _vod_url("episode", eid)
    return _range_proxy(url, f"episode {eid}")

# ---- image proxy: resize + cache on the box, fetched through the VPN --------
# Fixes http logos breaking on the https page, keeps image requests off your
# home IP, and shrinks posters to the size actually shown (much faster).
import io
import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
try:
    from PIL import Image, ImageOps
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False

IMG_DIR = os.path.join(os.environ.get("DATA_DIR", "/data"), "imgcache")
IMG_MAX_BYTES = 8 * 1024 * 1024

@app.route("/img")
def img():
    u = request.args.get("u", "")
    if not u.startswith(("http://", "https://")):
        abort(400)
    try:
        w = max(40, min(1280, int(request.args.get("w", "300"))))
    except ValueError:
        w = 300
    key = hashlib.sha1(f"{u}|{w}".encode()).hexdigest()
    path = os.path.join(IMG_DIR, key[:2], key + ".webp")
    if os.path.exists(path):
        return send_file(path, mimetype="image/webp", max_age=30 * 86400)
    try:
        r = S.get(u, timeout=15, stream=True)
        r.raise_for_status()
        raw = r.raw.read(IMG_MAX_BYTES + 1, decode_content=True)
        r.close()
    except Exception:
        abort(404)
    if len(raw) > IMG_MAX_BYTES:
        abort(413)
    if HAVE_PIL:
        try:
            im = Image.open(io.BytesIO(raw))
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB")
            im.thumbnail((w, w * 3))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            im.save(tmp, "WEBP", quality=82, method=4)
            os.replace(tmp, path)
            return send_file(path, mimetype="image/webp", max_age=30 * 86400)
        except Exception:
            pass
    return Response(raw, mimetype=r.headers.get("Content-Type", "image/jpeg"),
                    headers={"Cache-Control": "public, max-age=86400"})

# ---- movie details (plot, year, runtime, cast, backdrop) ---------------------
@app.route("/api/vod_info")
def api_vod_info():
    vid = request.args.get("id", "")
    if not vid.isdigit():
        abort(400)
    def b():
        d = _api("get_vod_info", vod_id=vid) or {}
        info = d.get("info") or {}
        md = d.get("movie_data") or {}
        _note_media("movie", vid, info)
        if md.get("container_extension"):
            VOD_EXT[vid] = md["container_extension"]
        bd = info.get("backdrop_path") or []
        if isinstance(bd, str):
            bd = [bd]
        rel = info.get("releasedate") or info.get("release_date") or ""
        return {"id": int(vid), "name": md.get("name") or info.get("name", ""),
                "plot": (info.get("plot") or info.get("description") or "").strip(),
                "genre": info.get("genre", ""), "year": str(rel)[:4],
                "duration": info.get("duration", ""), "rating": info.get("rating", ""),
                "cast": info.get("cast") or info.get("actors") or "",
                "director": info.get("director", ""),
                "cover": info.get("movie_image") or info.get("cover_big") or "",
                "backdrop": bd[0] if bd else "", "trailer": _trailer(info)}
    try:
        return jsonify(_cached(f"vodinfo:{vid}", 86400, b))
    except Exception as e:
        return jsonify({"error": str(e)}), 502

# ---- live guide: now / next for the channels on screen ----------------------
_EPG_POOL = ThreadPoolExecutor(max_workers=8)

def _b64(s):
    try:
        return base64.b64decode(s).decode("utf-8", "replace")
    except Exception:
        return s or ""

def _epg_one(sid):
    def b():
        d = _api("get_short_epg", stream_id=sid, limit=2) or {}
        out = []
        for e in (d.get("epg_listings") or [])[:2]:
            out.append({"title": _b64(e.get("title", "")).strip(),
                        "start": int(e.get("start_timestamp") or 0),
                        "end": int(e.get("stop_timestamp") or e.get("end_timestamp") or 0)})
        return out
    try:
        return _cached(f"epg:{sid}", 600, b)
    except Exception:
        return []

def _grid_one(sid):
    """The next several hours for one channel (for the TV guide grid)."""
    def b():
        d = _api("get_short_epg", stream_id=sid, limit=14) or {}
        out = []
        for e in (d.get("epg_listings") or []):
            st = int(e.get("start_timestamp") or 0)
            en = int(e.get("stop_timestamp") or e.get("end_timestamp") or 0)
            if st and en > st:
                out.append({"title": _b64(e.get("title", "")).strip(),
                            "desc": _b64(e.get("description", "")).strip()[:320],
                            "start": st, "end": en})
        out.sort(key=lambda x: x["start"])
        return out
    try:
        return _cached(f"grid:{sid}", 900, b)
    except Exception:
        return []

@app.route("/api/epg_grid")
def api_epg_grid():
    ids = [i for i in request.args.get("ids", "").split(",") if i.isdigit()][:40]
    return jsonify(dict(zip(ids, _EPG_POOL.map(_grid_one, ids))))

@app.route("/api/epg")
def api_epg():
    ids = [i for i in request.args.get("ids", "").split(",") if i.isdigit()][:40]
    return jsonify(dict(zip(ids, _EPG_POOL.map(_epg_one, ids))))

# ---- profiles (Netflix-style: 2 adults + 2 kids) ---------------------------
DATA_DIR = os.environ.get("DATA_DIR", "/data")
_io_lock = threading.Lock()
PROFILES_PATH = os.path.join(DATA_DIR, "profiles.json")
DEFAULT_PROFILES = [
    {"id": "a1", "name": "Adult 1", "kind": "adult", "color": "#8FA8FF"},
    {"id": "a2", "name": "Adult 2", "kind": "adult", "color": "#6FD3B8"},
    {"id": "k1", "name": "Kid 1",   "kind": "kids",  "color": "#FF9F7A"},
    {"id": "k2", "name": "Kid 2",   "kind": "kids",  "color": "#D3A4F0"},
]

def _profiles():
    try:
        with open(PROFILES_PATH) as f:
            p = json.load(f)
            if isinstance(p, list) and p:
                return p
    except Exception:
        pass
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(PROFILES_PATH, "w") as f:
            json.dump(DEFAULT_PROFILES, f)
    except Exception:
        pass
    return DEFAULT_PROFILES

PIN_TTL = 6 * 3600      # an unlocked adult profile stays open for 6 hours on that device

def _pin_ok(p, pin):
    import hashlib
    rec = p.get("pin") or {}
    if not rec or not pin:
        return False
    h = hashlib.sha256(f"{rec.get('salt')}|{pin}".encode()).hexdigest()
    return secrets.compare_digest(h, rec.get("h", ""))

def _is_open(p):
    if not p.get("pin"):
        return True
    return (session.get("unl") or {}).get(p["id"], 0) > time.time()

def _parent_present():
    adults = [p for p in _profiles() if p.get("kind") != "kids"]
    locked = [p for p in adults if p.get("pin")]
    return not locked or any(_is_open(p) for p in locked)

def _prof():
    pid = request.args.get("p") or request.cookies.get("profile") or ""
    profs = _profiles()
    kids = next((x for x in profs if x.get("kind") == "kids"), profs[0])
    p = next((x for x in profs if x["id"] == pid), None) \
        or next((x for x in profs if x.get("kind") != "kids" and not x.get("pin")), None) or kids
    # a PIN-locked profile that isn't unlocked on this device only ever sees kids content
    return p if _is_open(p) else kids

def _pid():
    return _prof()["id"]

def _kids_only():
    return _prof().get("kind") == "kids"

def _gate(items):
    """Restrict to kids content when a kids profile is active."""
    if _kids_only():
        return [x for x in items if x.get("g") == "Kids" or is_kids(x.get("name", ""), x.get("cat", ""))]
    return items

def _public(p):
    return {"id": p["id"], "name": p["name"], "kind": p.get("kind", "adult"), "color": p.get("color", "#8FA8FF"),
            "locked": bool(p.get("pin")), "open": _is_open(p), "bedtime": p.get("bedtime") or ""}

def _save_profiles(profs):
    with _io_lock:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = PROFILES_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(profs, f)
            os.replace(tmp, PROFILES_PATH)
        except Exception:
            pass

@app.route("/api/profiles", methods=["GET", "POST"])
def api_profiles():
    if request.method == "POST":
        if not _parent_present():
            return jsonify({"error": "Ask a grown-up to unlock their profile first."}), 403
        import hashlib
        d = request.get_json(force=True, silent=True) or {}
        profs = _profiles()
        for p in profs:
            if p["id"] != d.get("id"):
                continue
            if d.get("name"):
                p["name"] = str(d["name"]).strip()[:24]
            if d.get("color"):
                p["color"] = str(d["color"])[:9]
            if "pin" in d and p.get("kind") != "kids":
                pin = str(d["pin"] or "")
                if pin == "":
                    p.pop("pin", None)
                elif re.fullmatch(r"\d{4}", pin):
                    salt = secrets.token_hex(8)
                    p["pin"] = {"salt": salt, "h": hashlib.sha256(f"{salt}|{pin}".encode()).hexdigest()}
                    unl = dict(session.get("unl") or {}); unl[p["id"]] = time.time() + PIN_TTL
                    session["unl"] = unl
                else:
                    return jsonify({"error": "A PIN is 4 numbers."}), 400
            if "bedtime" in d and p.get("kind") == "kids":
                bt = str(d["bedtime"] or "")
                p["bedtime"] = bt if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", bt) else ""
        _save_profiles(profs)
        return jsonify([_public(p) for p in profs])
    return jsonify([_public(p) for p in _profiles()])

@app.route("/api/unlock", methods=["POST"])
def api_unlock():
    if _locked_out("pin"):
        return jsonify({"error": "Too many wrong PINs. Wait 15 minutes."}), 429
    d = request.get_json(force=True, silent=True) or {}
    if d.get("id") == "*":               # "a grown-up's PIN" - whichever adult it belongs to
        for p in _profiles():
            if p.get("kind") != "kids" and p.get("pin") and _pin_ok(p, str(d.get("pin", ""))):
                unl = dict(session.get("unl") or {}); unl[p["id"]] = time.time() + PIN_TTL
                session["unl"] = unl
                return jsonify({"ok": True, "id": p["id"]})
        _note_fail("pin")
        time.sleep(0.5)
        return jsonify({"error": "That PIN isn’t right."}), 403
    p = next((x for x in _profiles() if x["id"] == d.get("id")), None)
    if not p:
        return jsonify({"error": "No such profile."}), 404
    if not p.get("pin") or _pin_ok(p, str(d.get("pin", ""))):
        unl = dict(session.get("unl") or {}); unl[p["id"]] = time.time() + PIN_TTL
        session["unl"] = unl
        return jsonify({"ok": True})
    _note_fail("pin")
    time.sleep(0.5)
    return jsonify({"error": "That PIN isn’t right."}), 403

@app.route("/api/lock", methods=["POST"])
def api_lock():
    session["unl"] = {}
    return ("", 204)

# ---- adaptive recommendations (watch history, per profile) ------------------
def _hist_path(pid):
    return os.path.join(DATA_DIR, f"history_{pid}.json")

def _load_hist(pid):
    try:
        with open(_hist_path(pid)) as f:
            return json.load(f)
    except Exception:
        return []

def _log_watch(pid, item):
    with _io_lock:
        h = _load_hist(pid)
        h.append({"t": int(time.time()),
                  "type": item.get("type"), "id": item.get("id"),
                  "name": item.get("name", ""), "cat": item.get("cat", "")})
        h = h[-500:]
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = _hist_path(pid) + ".tmp"
            with open(tmp, "w") as f:
                json.dump(h, f)
            os.replace(tmp, _hist_path(pid))
        except Exception:
            pass

@app.route("/api/watch", methods=["POST"])
def api_watch():
    try:
        _log_watch(_pid(), request.get_json(force=True, silent=True) or {})
    except Exception:
        pass
    return ("", 204)

# ---- resume / progress (per profile) ----------------------------------------
def _prog_path(pid):
    return os.path.join(DATA_DIR, f"progress_{pid}.json")

def _load_prog(pid):
    try:
        with open(_prog_path(pid)) as f:
            return json.load(f)
    except Exception:
        return {}

def _save_prog(pid, p):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = _prog_path(pid) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(p, f)
        os.replace(tmp, _prog_path(pid))
    except Exception:
        pass

@app.route("/api/progress", methods=["POST"])
def api_progress_save():
    d = request.get_json(force=True, silent=True) or {}
    kind, cid = d.get("kind"), d.get("id")
    if not kind or cid is None:
        return ("", 204)
    pid = _pid()
    key = f"{kind}:{cid}"
    with _io_lock:
        p = _load_prog(pid)
        rec = p.get(key, {})
        rec.update({
            "kind": kind, "id": cid, "name": d.get("name", rec.get("name", "")),
            "cat": d.get("cat", rec.get("cat", "")), "logo": d.get("logo", rec.get("logo", "")),
            "pos": float(d.get("pos", 0) or 0), "dur": float(d.get("dur", 0) or 0),
            "t": int(time.time()),
        })
        if kind == "series":
            for k in ("ep_id", "ep_name", "ep_num", "season"):
                if d.get(k) is not None:
                    rec[k] = d[k]
        rec["done"] = bool(rec["dur"] and rec["pos"] / rec["dur"] > 0.93)
        p[key] = rec
        _save_prog(pid, p)
    return ("", 204)

# ---- favourites (My list + starred channels), per profile -------------------
def _fav_path(pid):
    return os.path.join(DATA_DIR, f"favs_{pid}.json")

def _load_favs(pid):
    try:
        with open(_fav_path(pid)) as f:
            return json.load(f)
    except Exception:
        return {}

@app.route("/api/favs", methods=["GET", "POST"])
def api_favs():
    pid = _pid()
    if request.method == "GET":
        return jsonify(_load_favs(pid))
    d = request.get_json(force=True, silent=True) or {}
    kind, cid = d.get("kind"), d.get("id")
    if kind not in ("movie", "series", "live") or cid in (None, ""):
        return jsonify({"error": "bad favourite"}), 400
    key = f"{kind}:{cid}"
    with _io_lock:
        favs = _load_favs(pid)
        if d.get("on", True):
            prev = favs.get(key) or {}
            favs[key] = {"kind": kind, "id": cid, "name": str(d.get("name", ""))[:120],
                         "logo": d.get("logo", ""), "cat": d.get("cat", ""), "t": int(time.time()),
                         "series": kind == "series"}
            orders = [f["o"] for f in favs.values() if f.get("kind") == kind and isinstance(f.get("o"), int)]
            if "o" in prev:
                favs[key]["o"] = prev["o"]
            elif orders:                       # you've put these in order: new ones go last
                favs[key]["o"] = max(orders) + 1
        else:
            favs.pop(key, None)
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = _fav_path(pid) + ".tmp"
            with open(tmp, "w") as f:
                json.dump(favs, f)
            os.replace(tmp, _fav_path(pid))
        except Exception:
            pass
    return jsonify(favs)

@app.route("/api/favs_order", methods=["POST"])
def api_favs_order():
    """Save the order you arranged your favourites in (channels, or My list)."""
    pid = _pid()
    d = request.get_json(force=True, silent=True) or {}
    kind, ids = d.get("kind"), d.get("ids") or []
    if kind not in ("movie", "series", "live") or not isinstance(ids, list):
        return jsonify({"error": "bad order"}), 400
    with _io_lock:
        favs = _load_favs(pid)
        for i, cid in enumerate(ids[:2000]):
            k = f"{kind}:{cid}"
            if k in favs:
                favs[k]["o"] = i
        try:
            tmp = _fav_path(pid) + ".tmp"
            with open(tmp, "w") as f:
                json.dump(favs, f)
            os.replace(tmp, _fav_path(pid))
        except Exception:
            pass
    return jsonify(favs)

def _fav_sort(f):
    """Your order first (if you've arranged them), otherwise newest first."""
    return (0, f["o"], 0) if isinstance(f.get("o"), int) else (1, 0, -f.get("t", 0))

# ---- "Not for me": hidden from recommendations and rails, per profile ---------
def _hid_path(pid):
    return os.path.join(DATA_DIR, f"hidden_{pid}.json")

def _load_hidden(pid):
    try:
        with open(_hid_path(pid)) as f:
            return json.load(f)
    except Exception:
        return {}

@app.route("/api/hidden", methods=["GET", "POST"])
def api_hidden():
    pid = _pid()
    if request.method == "GET":
        return jsonify(_load_hidden(pid))
    d = request.get_json(force=True, silent=True) or {}
    kind, cid = d.get("kind"), d.get("id")
    if kind not in ("movie", "series") or cid in (None, ""):
        return jsonify({"error": "bad item"}), 400
    with _io_lock:
        h = _load_hidden(pid)
        if d.get("on", True):
            h[f"{kind}:{cid}"] = {"cat": d.get("cat", ""), "t": int(time.time())}
        else:
            h.pop(f"{kind}:{cid}", None)
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(_hid_path(pid) + ".tmp", "w") as f:
                json.dump(h, f)
            os.replace(_hid_path(pid) + ".tmp", _hid_path(pid))
        except Exception:
            pass
    return jsonify(h)

@app.route("/api/progress_all")
def api_progress_all():
    return jsonify(_load_prog(_pid()))

def _reco(kind, pid):
    """kind: 'movies' | 'shows'. Rails learned from this profile's history."""
    from collections import Counter
    want = "movie" if kind == "movies" else "series"
    hist = [h for h in _load_hist(pid) if h.get("type") == want]
    prog = _load_prog(pid)
    allitems = _gate(_all_vod() if kind == "movies" else _all_series())
    byid = {str(x["id"]): x for x in allitems}

    # Continue Watching: unfinished progress entries, newest first, with resume
    cont = []
    for key, r in sorted(prog.items(), key=lambda kv: kv[1].get("t", 0), reverse=True):
        if r.get("kind") != want or r.get("done"):
            continue
        base = byid.get(str(r.get("id")))
        if not base and want == "movie":
            continue
        item = dict(base) if base else {"id": r.get("id"), "name": r.get("name", ""),
                                        "logo": r.get("logo", ""), "cat": r.get("cat", ""),
                                        "series": want == "series"}
        if want == "series":
            item["resume"] = {"kind": "episode", "playId": r.get("ep_id"),
                              "label": r.get("name", "") + " — " + (r.get("ep_name") or ""),
                              "pos": r.get("pos", 0)}
        else:
            item["resume"] = {"kind": "movie", "playId": r.get("id"),
                              "label": r.get("name", ""), "pos": r.get("pos", 0)}
        cont.append(item)
        if len(cont) >= 20:
            break

    watched = {str(h["id"]) for h in hist}
    rails = []
    if cont:
        rails.append({"title": "▶ Continue Watching", "items": cont})
    favs = sorted((f for f in _load_favs(pid).values() if f.get("kind") == want), key=_fav_sort)
    if favs:
        mine = []
        for f in favs:
            base = byid.get(str(f["id"]))
            mine.append(dict(base) if base else {"id": f["id"], "name": f["name"], "logo": f.get("logo", ""),
                                                 "cat": f.get("cat", ""), "series": want == "series"})
        rails.append({"title": "♥ My list", "items": mine})
    if not hist:
        return rails

    now = time.time()
    hidden = _load_hidden(pid)
    hid_ids = {k.split(":", 1)[1] for k in hidden if k.startswith(want + ":")}
    aff = Counter()
    for h in hist:
        if h.get("cat"):
            aff[h["cat"]] += 1.0 / (1 + (now - h.get("t", now)) / 86400 / 14)
    for k, h in hidden.items():          # "Not for me" pushes that kind of thing down
        if k.startswith(want + ":") and h.get("cat"):
            aff[h["cat"]] -= 0.6
    top = [c for c, v in aff.most_common(6) if v > 0][:4]
    foryou = _recent_sort([x for x in allitems if x.get("cat") in top
                           and str(x["id"]) not in watched and str(x["id"]) not in hid_ids])[:24]
    if foryou:
        rails.append({"title": "✨ Recommended for you", "items": foryou})
    last = hist[-1]
    if last.get("cat"):
        pool = _recent_sort([x for x in allitems if x.get("cat") == last["cat"]
                             and str(x["id"]) != str(last["id"]) and str(x["id"]) not in hid_ids])[:24]
        if pool:
            rails.append({"title": f"Because you watched {last['name']}", "items": pool})
    return rails

@app.route("/api/reco")
def api_reco():
    kind = request.args.get("type", "movies")
    try:
        return jsonify(_reco(kind if kind in ("movies", "shows") else "movies", _pid()))
    except Exception:
        return jsonify([])

# ---- static + health --------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")

@app.route("/sw.js")
def service_worker():
    r = send_from_directory(STATIC_DIR, "sw.js", mimetype="text/javascript")
    r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    r.headers["Service-Worker-Allowed"] = "/"
    return r

@app.route("/<path:fname>")
def static_files(fname):
    return send_from_directory(STATIC_DIR, fname)

@app.route("/healthz")
def healthz():
    ok = bool(PORTAL and USER and PASS)
    return ({"ok": ok, "portal_set": bool(PORTAL)}, 200 if ok else 503)

@app.route("/livecheck")
def livecheck():
    try:
        info = _api("get_live_streams")
        n = len(info) if isinstance(info, list) else 0
        return ({"ok": n > 0, "count": n, "portal": _host(PORTAL)}, 200 if n > 0 else 503)
    except Exception as e:
        return ({"ok": False, "error": str(e)}, 503)

# ---- warm the heavy caches on boot so first open is instant -----------------
def _warm():
    time.sleep(2)
    for fn in (_build_live, _all_vod, _all_series):
        try:
            if fn is _build_live:
                _cached("live", TTL["live"], _build_live)
            elif fn is _all_vod:
                _cached("vod_rails", TTL["vod"], lambda: _rails_from(_all_vod()))
            else:
                _cached("series_rails", TTL["series"], lambda: _rails_from(_all_series()))
        except Exception:
            pass

if PORTAL and USER and PASS:
    threading.Thread(target=_warm, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8100)
