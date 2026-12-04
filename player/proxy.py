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
from flask import (Flask, Response, request, jsonify, send_from_directory,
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
_OPEN = {"/login", "/healthz", "/livecheck", "/style.css", "/manifest.json", "/sw.js"}

@app.before_request
def _auth_gate():
    if not UI_PASS:
        return  # auth disabled (e.g. behind Caddy basic auth)
    p = request.path
    if p in _OPEN or p.startswith("/icon") or p.startswith("/fonts/"):
        return
    if session.get("ok"):
        return
    if p == "/":
        return redirect("/login")
    # Signed-out API call: most likely an old cached copy of the app. Tell the
    # browser to drop its cached files and service worker so the next launch
    # loads the current app (and its sign-in page) from the box.
    return Response('{"error": "Please sign in again."}', status=401, mimetype="application/json",
                    headers={"Clear-Site-Data": '"cache", "storage"', "Cache-Control": "no-store"})

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if UI_PASS and secrets.compare_digest(request.form.get("password", ""), UI_PASS):
            session.permanent = True
            session["ok"] = True
            return redirect("/")
        return redirect("/login?e=1")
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
    cats = _cats("get_live_categories")
    out = []
    for s in _api("get_live_streams"):
        name = (s.get("name") or "").strip()
        cat = cats.get(str(s.get("category_id")), "Other")
        if not _keep(name, cat):
            continue
        out.append({"id": s.get("stream_id"), "name": name,
                    "logo": s.get("stream_icon") or "", "cat": cat,
                    "num": s.get("num")})
    out.sort(key=lambda x: (x["cat"].lower(),
                            x["num"] if isinstance(x["num"], int) else 1e9,
                            x["name"].lower()))
    return out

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

def _vod_item(s, cat=""):
    sid = s.get("stream_id")
    ext = s.get("container_extension") or "mp4"
    VOD_EXT[str(sid)] = ext
    return {"id": sid, "name": (s.get("name") or "").strip(),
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
    rails.append({"title": "⭐ New", "items": _recent_sort(items)[:24]})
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
            return jsonify(_gate([x for x in _all_vod() if q in x["name"].lower()])[:120])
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
    return {"id": s.get("series_id"), "name": (s.get("name") or "").strip(),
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
            return jsonify(_gate([x for x in _all_series() if q in x["name"].lower()])[:120])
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
            "cover": raw.get("cover", ""), "backdrop": bd[0] if bd else ""}
    return jsonify({"info": raw, "meta": meta, "seasons": seasons})

# ---- LIVE playback (HLS, rewritten) -----------------------------------------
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
    r = S.get(url, timeout=25, allow_redirects=True); r.raise_for_status(); _allow(r.url)
    return _rewrite(r.text, r.url)

@app.route("/play/<int:stream_id>.m3u8")
def play(stream_id):
    url = f"{PORTAL}/live/{quote(USER, safe='')}/{quote(PASS, safe='')}/{stream_id}.m3u8"
    try:
        return Response(_manifest(url), mimetype="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-store"})
    except Exception as e:
        return Response(f"# {e}\n", status=502, mimetype="application/vnd.apple.mpegurl")

@app.route("/play/raw.m3u8")
def play_raw():
    u = request.args.get("u", "")
    if not u or not _is_allowed(u):
        abort(403)
    try:
        return Response(_manifest(u), mimetype="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-store"})
    except Exception as e:
        return Response(f"# {e}\n", status=502, mimetype="application/vnd.apple.mpegurl")

@app.route("/seg")
def seg():
    u = request.args.get("u", "")
    if not u or not _is_allowed(u):
        abort(403)
    try:
        up = S.get(u, timeout=25, stream=True, allow_redirects=True)
    except Exception as e:
        return Response(f"segment error: {e}", status=502)
    ct = up.headers.get("Content-Type", "video/mp2t")
    def gen():
        try:
            for c in up.iter_content(65536):
                if c: yield c
        finally:
            up.close()
    return Response(gen(), mimetype=ct,
                    headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})

# ---- VOD / episode playback (progressive mp4/mkv, with Range) ---------------
def _range_proxy(url):
    _allow(url)
    fwd = {}
    if request.headers.get("Range"):
        fwd["Range"] = request.headers["Range"]
    try:
        up = S.get(url, headers=fwd, timeout=30, stream=True, allow_redirects=True)
    except Exception as e:
        return Response(f"vod error: {e}", status=502)
    status = up.status_code
    ct = up.headers.get("Content-Type", "video/mp4")
    hdrs = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    for h in ("Content-Range", "Content-Length"):
        if h in up.headers:
            hdrs[h] = up.headers[h]
    def gen():
        try:
            for c in up.iter_content(131072):
                if c: yield c
        finally:
            up.close()
    return Response(gen(), status=status, mimetype=ct, headers=hdrs)

@app.route("/movie/<int:vid>")
def movie(vid):
    ext = VOD_EXT.get(str(vid))
    if not ext:
        try:
            info = _api("get_vod_info", vod_id=vid)
            ext = (info.get("movie_data", {}) or {}).get("container_extension") or "mp4"
            VOD_EXT[str(vid)] = ext
        except Exception:
            ext = "mp4"
    url = f"{PORTAL}/movie/{quote(USER, safe='')}/{quote(PASS, safe='')}/{vid}.{ext}"
    return _range_proxy(url)

@app.route("/episode/<int:eid>")
def episode(eid):
    ext = EP_EXT.get(str(eid), "mp4")
    url = f"{PORTAL}/series/{quote(USER, safe='')}/{quote(PASS, safe='')}/{eid}.{ext}"
    return _range_proxy(url)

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
                "backdrop": bd[0] if bd else ""}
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

def _prof():
    pid = request.args.get("p") or request.cookies.get("profile") or ""
    profs = _profiles()
    for p in profs:
        if p["id"] == pid:
            return p
    return profs[0]

def _pid():
    return _prof()["id"]

def _kids_only():
    return _prof().get("kind") == "kids"

def _gate(items):
    """Restrict to kids content when a kids profile is active."""
    if _kids_only():
        return [x for x in items if is_kids(x.get("name", ""), x.get("cat", ""))]
    return items

@app.route("/api/profiles", methods=["GET", "POST"])
def api_profiles():
    if request.method == "POST":
        d = request.get_json(force=True, silent=True) or {}
        profs = _profiles()
        for p in profs:
            if p["id"] == d.get("id"):
                if d.get("name"):
                    p["name"] = str(d["name"])[:24]
                if d.get("color"):
                    p["color"] = str(d["color"])[:9]
        with _io_lock:
            try:
                with open(PROFILES_PATH, "w") as f:
                    json.dump(profs, f)
            except Exception:
                pass
        return jsonify(profs)
    return jsonify(_profiles())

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
    if not hist:
        return rails

    now = time.time()
    aff = Counter()
    for h in hist:
        if h.get("cat"):
            aff[h["cat"]] += 1.0 / (1 + (now - h.get("t", now)) / 86400 / 14)
    top = [c for c, _ in aff.most_common(4)]
    foryou = _recent_sort([x for x in allitems
                           if x.get("cat") in top and str(x["id"]) not in watched])[:24]
    if foryou:
        rails.append({"title": "✨ Recommended for you", "items": foryou})
    last = hist[-1]
    if last.get("cat"):
        pool = _recent_sort([x for x in allitems
                             if x.get("cat") == last["cat"] and str(x["id"]) != str(last["id"])])[:24]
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
