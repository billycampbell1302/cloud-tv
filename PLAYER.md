# Cloud TV — native player, always-on VPN, self-healing

A clean media app for your IPTV: Live / Movies / Shows, curated to the
household, served over your HTTPS link for Tesla + iPad, streamed natively
(smooth, with sound) through a Surfshark VPN with a killswitch.

## One-time setup on the box

```bash
cd ~/cloud-tv && git pull
./scripts/09-player.sh      # auto-fills your login from the last capture; asks once for the Surfshark key
./scripts/13-login.sh       # sign in once per device (replaces the every-visit password prompt)
./scripts/12-watchdog.sh    # turns on automatic portal self-healing (checks every 20 min)
```

## What's in the app

- **Who's watching?** 2 adult + 2 kids profiles (tap *Edit names*). Kids profiles only
  ever see kids channels, films and shows. Each profile has its own history.
- **Live** — in Sky order with real Sky numbers (BBC One 101, ITV1 103 …). Every
  provider copy of a channel (HD/FHD/SD/backup/regional) is merged into one entry;
  the extras become **sources** in the player. If a version is dead, the next one
  is tried automatically. Regional BBC/ITV default to East/Anglia, then London.
  Shopping, religion, gambling, PPV placeholders, 24/7 loops, radio and overseas
  channels are hidden. Star a channel in the player to add it to **Favourites**.
- **Movies / Shows** — a featured hero, then rails: Continue watching, Recommended
  for you, Because you watched…, New, Family, and genres (incl. Classics).
- Tap anything for details (plot, year, runtime, cast) and **+** to add it to **My list**.
  Series remember your episode and roll on to the next one. Watched titles get a tick.
- **Films in .mkv / Dolby audio** (which iPads can't play) are repackaged on the box as
  you press play: video untouched, audio converted to AAC. Seconds to start.
- Your plan allows **one stream at a time**, so the box only ever holds one.
- **Tesla mode** — the car button in the top bar: bigger type and touch targets.
- Images are resized and cached on the box (fast, and fetched through the VPN).

Then open your link (same as before):  **https://<your-ip>-sslip.io**
On iPhone/iPad: Share → **Add to Home Screen** for the app feel.

## How it's wired

- **player** (Flask) serves the UI and proxies the portal so the browser only
  ever talks HTTPS to your box. Live = HLS; Movies/Shows = range-proxied MP4.
- **gluetun** runs WireGuard (Surfshark). The player shares its network, so
  **all stream traffic exits via the VPN**, with a killswitch (no leaks).
- **redroid + ws-scrcpy** only run during self-heal (the `probe` profile).

## Family controls

- **PIN lock** for grown-up profiles: Who's watching → Edit profiles → tap a profile.
  The box enforces it: a locked profile shows only kids content until its PIN is
  entered (stays open 6 hours on that device; switching profile locks it again).
- **Bedtime** for kids profiles (same place): Cloud TV rests until 6:30am.
- Changing profiles needs a grown-up's PIN once any PIN is set.

## Live extras

- **Start over** and **Earlier** (catch-up) appear on channels your provider records.
- **Not for me** (thumbs-down on a title) hides it and steers recommendations.
- **Up next** card at the end of an episode; plays itself after 10 seconds.
- Search finds channels (name or number), films and shows together.

## Looks after itself

- Updates install automatically, but **never while someone is watching**.
- VPN check every 10 minutes: a working tunnel is never touched; one that's broken for two
  checks in a row is restarted (moving to an address Surfshark still lists, if ours has gone).
- Films and channels that drop part-way pick up where they stopped by themselves.
- Nightly backup at 03:47 to `~/cloud-tv-backups` (last 14 nights).
- Sign-in and PINs lock for 15 minutes after 5 wrong tries.
- Renewal reminder in the app 3 weeks before the subscription ends.
- New Surfshark key: `./scripts/14-vpn-key.sh`
- The Android probe is switched off whenever a re-capture isn't running, so its
  TV apps can never sit on the plan's one stream in the background.
- **One stream at a time:** when the provider says the plan is in use, the app
  waits up to a minute for it to free up (changing channel often needs a few
  seconds while the provider lets go of the last one) and starts by itself.
  It only blames a channel when the provider sends nothing; it only says the plan
  is in use elsewhere when the provider actually turns the stream away.

## Curation (tune to taste)

Create `/etc/cloud-tv/prefs.json` on the box and `docker compose up -d player`:

```json
{
  "regions": ["east", "anglia", "london"],
  "uk_only": true,
  "english_only": true,
  "hide_name":  ["wwe", "racing"],
  "hide_cat":   ["sports ppv"],
  "extra_kids": ["horrid henry", "hey duggee"]
}
```

- `regions` sets which regional BBC/ITV version plays first.
- `uk_only` hides overseas English-language channels (US, Canada, Australia …).
- `english_only` drops non-English channels/movies/shows.
- Movies & Shows get **⭐ New** and **👨‍👩‍👧 Family** views pinned to the front.
- Adult / placeholder / divider junk is always removed.

## If the provider moves the portal

Nothing to do — the **watchdog** notices within ~20 min and self-heals
(re-captures the new portal, validates it through the VPN, restarts the player).

Manual trigger if you ever want it:
```bash
./scripts/11-recapture.sh          # fully automatic
./scripts/11-recapture.sh assist   # you tap play once in the mirror
tail -f ~/cloud-tv/watchdog.log    # watch it work
```

## If something won't play

Open **Status** (on the "Who's watching?" screen, or `/status`): version, how
long the box has been running, streams in use, VPN location, a speed test, and
the box's recent events and playback problems. A screenshot of it says most of
what the commands below would.

```bash
docker exec -i player python - < scripts/diag.py   # limits, provider IP, test plays
docker logs player --tail 50                       # why a channel/film was refused
```
