#!/usr/bin/env python3
"""
Extract the Xtream-Codes portal + login from a mitmproxy flow dump.

Used by:
  * 09-player.sh   (first-time setup: avoid retyping the login)
  * 11-recapture.sh / the watchdog (self-heal when the provider rotates
    the portal domain)

Reads the raw flow file as bytes and pulls out:
  * user / pass  from a   /live/<user>/<pass>/<id>.m3u8   path, or a
                          get.php?username=..&password=..  query
  * portal host  from the host serving player_api.php / the live path,
                 ignoring ad & analytics domains.

Prints shell-eval-able lines:
    PORTAL=http://host[:port]
    USER=...
    PASS=...
Exit 0 on success, 2 if nothing usable was found.
"""

import re
import sys
from collections import Counter

AD_NOISE = re.compile(
    r"(google|gstatic|doubleclick|googletag|analytics|cloudflare|"
    r"smartyads|guidemefast|countly|nel|schemas|facebook|crashlytics|"
    r"googleapis|gvt1|gvt2|ggpht|youtube)",
    re.I,
)

def read(path):
    with open(path, "rb") as f:
        return f.read().decode("latin-1", "replace")

def find_login(blob):
    # Primary: /live/USER/PASS/ID.m3u8  (also .ts)
    for m in re.finditer(r"/live/([^/\s]{1,80})/([^/\s]{1,80})/\d+\.(?:m3u8|ts)", blob):
        u, p = m.group(1), m.group(2)
        if u and p and "%" not in u:
            return u, p
    # Fallback: get.php?username=..&password=..
    m = re.search(r"[?&]username=([^&\s]{1,80})&password=([^&\s]{1,80})", blob)
    if m:
        return m.group(1), m.group(2)
    return None, None

def find_portal(blob):
    # Collect host tokens near player_api.php / /live/ references.
    hosts = Counter()
    # mitmproxy serialises hosts as  host;<len>:<hostname>
    host_re = re.compile(r"host;\d+:([A-Za-z0-9.\-]+)")
    # Walk anchors (api or live paths) and grab the nearest host token.
    for anchor in re.finditer(r"(player_api\.php|/live/[^/\s]+/[^/\s]+/\d+\.(?:m3u8|ts))", blob):
        a = anchor.start()
        window = blob[max(0, a - 400): a + 400]
        for hm in host_re.finditer(window):
            h = hm.group(1)
            if h and not AD_NOISE.search(h) and "." in h:
                hosts[h] += 1
    if not hosts:
        # last resort: any non-noise host token in the whole blob
        for hm in host_re.finditer(blob):
            h = hm.group(1)
            if h and not AD_NOISE.search(h) and "." in h:
                hosts[h] += 1
    if not hosts:
        return None
    return hosts.most_common(1)[0][0]

def main():
    if len(sys.argv) < 2:
        print("usage: parse-creds.py <flows-file>", file=sys.stderr)
        return 2
    blob = read(sys.argv[1])
    u, p = find_login(blob)
    host = find_portal(blob)
    if not (u and p and host):
        print("# could not extract portal/login", file=sys.stderr)
        return 2
    print(f"PORTAL=http://{host}")
    print(f"USER={u}")
    print(f"PASS={p}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
