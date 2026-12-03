# Put your APK files here

Drop your two app installers in this folder, e.g.:

```
apks/ibo.apk
apks/purple.apk
```

Then run `../scripts/03-apks.sh` to install them into the cloud Android.

These files are **git-ignored on purpose** — they never get uploaded to GitHub.

## Getting the APKs onto the server (from an iPad)

**Option A — Termius SFTP (easiest):**
In Termius, open the server's SFTP tab, navigate to `cloud-tv/apks/`, and upload
the `.apk` files from your iPad's Files app.

**Option B — download directly on the server:**
If the APK is hosted somewhere you can link to:
```
cd ~/cloud-tv/apks
curl -L -o ibo.apk "https://.../ibo.apk"
```

The IBO Pro Player APK is the one already pulled from your Fire Stick. For
Purple, grab its APK the same way you installed it on the Fire Stick (its
download/APK link), or extract it from the stick.
