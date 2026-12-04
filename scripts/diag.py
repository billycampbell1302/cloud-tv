#!/usr/bin/env python3
"""
Cloud TV playback check. Standard library only, so it runs anywhere:

  through the VPN (as the player sees it):
      docker exec -i player python - < scripts/diag.py
  straight from the box (no VPN), to compare:
      sudo python3 scripts/diag.py

Prints your subscription limits, which IP the provider sees, and whether a
handful of channels and a film actually start. Never prints your password.
"""
import os, re, json, ssl, time, urllib.request, urllib.error
from urllib.parse import quote

def load_env():
    env = dict(os.environ)
    p = "/etc/cloud-tv/iptv.env"
    if not env.get("IPTV_PORTAL") and os.path.exists(p):
        for line in open(p):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                env[k] = v
    return env

E = load_env()
PORTAL, USER, PASS = E.get("IPTV_PORTAL", "").rstrip("/"), E.get("IPTV_USER", ""), E.get("IPTV_PASS", "")
UA = E.get("IPTV_UA", "VLC/3.0.20 LibVLC/3.0.20")
CTX = ssl.create_default_context()

def hide(s):
    return str(s).replace(PASS, "***").replace(quote(PASS, safe=""), "***") if PASS else str(s)

def get(url, rng=None, limit=4096, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Range": rng} if rng else {})})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            body = r.read(limit)
            return r.status, r.geturl(), dict(r.headers), body, time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, url, dict(e.headers or {}), (e.read(400) if e.fp else b""), time.time() - t
    except Exception as e:
        return None, url, {}, str(e).encode(), time.time() - t

def api(action=None, **kw):
    q = f"{PORTAL}/player_api.php?username={quote(USER, safe='')}&password={quote(PASS, safe='')}"
    if action:
        q += "&action=" + action
    for k, v in kw.items():
        q += f"&{k}={v}"
    st, _, _, body, _ = get(q, limit=50_000_000, timeout=60)
    return st, (json.loads(body) if st == 200 else None)

print("=" * 64)
print(" Cloud TV playback check")
print("=" * 64)
if not (PORTAL and USER and PASS):
    raise SystemExit("No login found. Run scripts/09-player.sh first.")

st, _, _, ip, _ = get("https://api.ipify.org", timeout=10)
print(f"Provider sees this IP : {ip.decode(errors='ignore') if st == 200 else 'unknown'}")
print(f"Portal                : {PORTAL}")

st, info = api()
if not info:
    print(f"!! Login check failed (HTTP {st}). The portal may be down or the login changed.")
    raise SystemExit(1)
ui, si = info.get("user_info", {}), info.get("server_info", {})
exp = ui.get("exp_date")
print(f"Account status        : {ui.get('status')}")
print(f"Expires               : {time.strftime('%d %b %Y', time.localtime(int(exp))) if str(exp).isdigit() else exp}")
print(f"Connections allowed   : {ui.get('max_connections')}")
print(f"Connections in use now: {ui.get('active_cons')}   <-- if this equals the line above, nothing else can play")
print(f"Formats allowed       : {ui.get('allowed_output_formats')}")
print(f"Server                : {si.get('url')}:{si.get('port')}  ({si.get('server_protocol')})")

print("\n-- Live channels --------------------------------------------")
st, streams = api("get_live_streams")
streams = streams or []
want = re.compile(r"\b(bbc one|bbc two|itv ?1|channel 4|channel 5|sky news|sky max|dave|e4|film4)\b", re.I)
picks = [s for s in streams if want.search(s.get("name", ""))][:10] or streams[:10]
ok = 0
for s in picks:
    sid, name = s.get("stream_id"), s.get("name", "")[:38]
    url = f"{PORTAL}/live/{quote(USER, safe='')}/{quote(PASS, safe='')}/{sid}.m3u8"
    st, final, hdr, body, dt = get(url)
    verdict = ""
    if st == 200 and body.startswith(b"#EXTM3U"):
        seg = next((l for l in body.decode(errors="ignore").splitlines() if l and not l.startswith("#")), None)
        if seg:
            segurl = urllib.request.urljoin(final, seg)
            s2, _, _, b2, dt2 = get(segurl, limit=200_000)
            verdict = f"PLAYS  (manifest {dt:.1f}s, video {s2} {len(b2)//1024}KB in {dt2:.1f}s)" if s2 == 200 and b2 else f"manifest ok, VIDEO FAILED ({s2})"
            ok += s2 == 200 and bool(b2)
        else:
            verdict = "manifest empty"
    else:
        verdict = f"REFUSED  HTTP {st}  {hide(body[:80])!r}"
    print(f"  {name:<38} {verdict}")
print(f"  -> {ok}/{len(picks)} started")

print("\n-- A film ---------------------------------------------------")
st, vods = api("get_vod_streams")
for v in (vods or [])[:2]:
    ext = v.get("container_extension") or "mp4"
    url = f"{PORTAL}/movie/{quote(USER, safe='')}/{quote(PASS, safe='')}/{v.get('stream_id')}.{ext}"
    st, final, hdr, body, dt = get(url, rng="bytes=0-1023", limit=1024)
    rng = hdr.get("Content-Range") or hdr.get("content-range")
    print(f"  {v.get('name','')[:38]:<38} .{ext}  HTTP {st}  range={'yes' if st == 206 else 'NO'}  {rng or ''}")

st, info2 = api()
print(f"\nConnections in use after test: {(info2 or {}).get('user_info', {}).get('active_cons')}")
print("=" * 64)
