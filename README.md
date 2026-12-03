# cloud-tv

Run your Fire TV apps (IBO Pro Player, Purple) on a **cloud Android** box and
watch/control them from **any browser** — iPad, laptop, or the Tesla.

It works by running real Android in a container (**Redroid**) on your Oracle
free-tier server, installing your APKs into it, and streaming its screen to a
web page (**ws-scrcpy**) that you can also click/tap to control. A tunnel
(**Tailscale**) lets you reach it from anywhere without opening ports.

```
Oracle cloud server (Ubuntu ARM)
  ├─ Redroid        = real Android 13, runs IBO + Purple
  └─ ws-scrcpy      = live, controllable screen in a browser (port 8000)
        │
     Tailscale      = secure link to your iPad / phone (and the Tesla via Funnel)
```

---

## One-time build (run these in order on the server)

You are already SSH'd into the Oracle box as `ubuntu`. Pull this repo and run
the phases one at a time — **don't** blast through them; each phase has a check
at the end so we catch problems early.

```bash
git clone https://github.com/billycampbell1302/cloud-tv.git
cd cloud-tv
chmod +x bootstrap.sh scripts/*.sh
```

### Phase 0 — reachability (already passed, but harmless to re-run)
```bash
./scripts/00-ip-check.sh
```

### Phase 1 — base system + Redroid (cloud Android)
```bash
./scripts/01-base.sh      # docker, kernel module for Android
./scripts/02-redroid.sh   # start the Android container
```
Then check it booted:
```bash
./scripts/adb.sh shell getprop sys.boot_completed   # want: 1
```

### Phase 2 — install your apps
Put your APK files in the `apks/` folder first (see `apks/README.md`), then:
```bash
./scripts/03-apks.sh
```

### Phase 3 — the web mirror
```bash
./scripts/04-wsscrcpy.sh
```
Now browse to `http://<server-ip>:8000` from a device on the same tunnel.

### Phase 4 — the tunnel (so iPad / Tesla can reach it)
```bash
./scripts/05-tailscale.sh
```

### Phase 5 — auto-update from GitHub (run once)
```bash
./scripts/06-autoupdate.sh
```
After this, every change pushed to the repo is pulled and applied here
automatically within ~15 min. You never SSH in to update again.

---

## Daily use
Once built, it all auto-starts on boot and keeps itself updated from GitHub.
You just open the web page. Nothing to touch on any Fire Stick or the server.

**Pull the latest changes right now** (instead of waiting for the 15-min timer):
```bash
cd ~/cloud-tv && ./update.sh
```

## Handy commands
```bash
./scripts/adb.sh devices          # is Android connected?
./scripts/adb.sh shell            # a shell inside Android
./scripts/status.sh               # what's running
docker compose logs -f redroid    # Android logs
docker compose logs -f ws-scrcpy  # mirror logs
```

## Notes / honesty
- **Video** is the priority; **audio** through ws-scrcpy is experimental and may
  need extra work — we sort that after picture is working.
- Software video decode on 1 core can be soft/laggy. If so, resize the Oracle
  instance to 2 cores / 12 GB (Stop → Edit shape) — no rebuild needed.
- The real unknown is whether the IPTV panel accepts a datacentre IP at *login*.
  We find out the first time the app signs in inside Redroid.
