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
import threading
from urllib.parse import quote, urlsplit

import requests
from flask import Flask, Response, request, jsonify, send_from_directory, abort

PORTAL = os.environ.get("IPTV_PORTAL", "").rstrip("/")
USER = os.environ.get("IPTV_USER", "")
PASS = os.environ.get("IPTV_PASS", "")
UA = os.environ.get("IPTV_UA", "VLC/3.0.20 LibVLC/3.0.20")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app = Flask(__name__, static_folder=None)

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
        return jsonify(_cached("live", TTL["live"], _build_live))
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

def _vod_item(s):
    sid = s.get("stream_id")
    ext = s.get("container_extension") or "mp4"
    VOD_EXT[str(sid)] = ext
    return {"id": sid, "name": (s.get("name") or "").strip(),
            "logo": s.get("stream_icon") or s.get("cover") or "",
            "ext": ext, "rating": s.get("rating") or "",
            "added": s.get("added") or "", "cat": ""}

def _all_vod():
    def b():
        out = []
        for s in _api("get_vod_streams"):
            name = (s.get("name") or "").strip()
            if _keep(name, ""):
                out.append(_vod_item(s))
        return out
    return _cached("vod:__all__", TTL["vod"], b)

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
    try:
        if cat == "__new__":
            return jsonify(_recent_sort(_all_vod())[:150])
        if cat == "__family__":
            fam = [x for x in _all_vod() if is_kids(x["name"])]
            return jsonify(_recent_sort(fam)[:300])
        def b():
            kw = {"category_id": cat} if cat else {}
            out = [_vod_item(s) for s in _api("get_vod_streams", **kw)
                   if _keep((s.get("name") or "").strip(), "")]
            out.sort(key=lambda x: x["name"].lower())
            return out
        return jsonify(_cached(f"vod:{cat}", TTL["vod"], b))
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

def _series_item(s):
    return {"id": s.get("series_id"), "name": (s.get("name") or "").strip(),
            "logo": s.get("cover") or "", "rating": s.get("rating") or "",
            "added": s.get("last_modified") or s.get("added") or "",
            "plot": (s.get("plot") or "")[:300]}

def _all_series():
    def b():
        return [_series_item(s) for s in _api("get_series")
                if _keep((s.get("name") or "").strip(), "")]
    return _cached("series:__all__", TTL["series"], b)

@app.route("/api/series")
def api_series():
    cat = request.args.get("cat", "")
    try:
        if cat == "__new__":
            return jsonify(_recent_sort(_all_series())[:150])
        if cat == "__family__":
            fam = [x for x in _all_series() if is_kids(x["name"])]
            return jsonify(_recent_sort(fam)[:300])
        def b():
            kw = {"category_id": cat} if cat else {}
            out = [_series_item(s) for s in _api("get_series", **kw)
                   if _keep((s.get("name") or "").strip(), "")]
            out.sort(key=lambda x: x["name"].lower())
            return out
        return jsonify(_cached(f"series:{cat}", TTL["series"], b))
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
    return jsonify({"info": info.get("info", {}), "seasons": seasons})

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

# ---- static + health --------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")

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

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8100)
