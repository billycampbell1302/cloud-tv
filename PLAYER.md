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
- **Live** — Sky-style guide: genres, channel numbers, logos, *now on* with progress,
  and what's next. In the player: channel up/down (or arrow keys) and a pull-out guide.
- **Movies / Shows** — a featured hero, then rails: Continue watching, Recommended
  for you, Because you watched…, New, Family, and genres (incl. Classics).
- Tap anything for details (plot, year, runtime, cast). Series remember your episode
  and roll on to the next one automatically. Watched titles get a tick.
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

## Curation (tune to taste)

Create `/etc/cloud-tv/prefs.json` on the box and `docker compose up -d player`:

```json
{
  "english_only": true,
  "hide_name":  ["wwe", "racing"],
  "hide_cat":   ["sports ppv"],
  "extra_kids": ["horrid henry", "hey duggee"]
}
```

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
