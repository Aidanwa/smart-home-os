# Running the whole stack on the Raspberry Pi 4

The goal is to run everything on `<pi-host>`, the Pi that already runs Mosquitto + Zigbee2MQTT, so the PC can be off.

## 0. Prerequisites (check these first)

- **64-bit OS.** `uname -m` must print `aarch64`. On `armv7l` (32-bit Raspberry Pi OS) the Python wheels (ctranslate2, onnxruntime, asyncpg) won't install, so reflash with Raspberry Pi OS Lite **64-bit**.
- **RAM.** On a 4 GB or 8 GB Pi this is comfortable. On 2 GB it's tight: whisper loads about 200–300 MB, plus postgres, redis, Z2M, and two Python services. Add swap (`sudo dphys-swapfile`, `CONF_SWAPSIZE=2048`) either way, because the frontend `npm run build` peaks high.
- **Storage: use a USB 3 SSD rather than the SD card** if you can (boot from it, or at least put the repo/`volumes/` on it). Postgres, redis snapshots and docker logs write constantly, and SD cards die from that. This is the biggest reliability factor.
- **Power:** use the official 5V/3A supply. Undervoltage causes random hangs (`vcgencmd get_throttled` should print `0x0`).

## 1. Install Docker on the Pi

```sh
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER     # log out/in afterwards
sudo systemctl enable docker      # start on boot; compose services use restart: unless-stopped
```

## 2. Confirm the MQTT broker accepts non-localhost connections

The containers reach the broker through the Docker bridge (`host.docker.internal` → `172.17.0.1`), not via localhost. On `<pi-host>`, Mosquitto has `listener 1883 127.0.0.1` (anonymous, local only) and `listener 1884 0.0.0.0` (password auth). The containers must therefore use **1884 + `<mqtt-user>`**, the same `MQTT_PORT`/`MQTT_USERNAME`/`MQTT_PASSWORD` the PC already uses. 1883 isn't reachable from inside Docker.

## 3. Get the code + secrets onto the Pi

```sh
git clone <repo> ~/smart-home-os && cd ~/smart-home-os
```

Copy these from the PC. They are git-ignored, so `scp` them over Tailscale:
- `.env`: copy it **as-is**, then edit only the two lines below. **Keep `JWT_SECRET_KEY` identical**, because it's the key for every encrypted secret in the DB (Spotify tokens, API keys).
  ```
  TLS_HOST=<pi-host>.<tailnet>.ts.net
  MQTT_HOST=host.docker.internal
  ```
- `certs/`: or generate fresh ones on the Pi (next step).

## 4. TLS cert (and renewal)

```sh
sudo tailscale cert --cert-file certs/<pi-host>.<tailnet>.ts.net.crt \
                    --key-file  certs/<pi-host>.<tailnet>.ts.net.key \
                    <pi-host>.<tailnet>.ts.net
sudo chown $USER certs/*
```

Tailscale certs last **90 days**. Add a monthly root cron job (`sudo crontab -e`) that renews the cert and restarts the gateway:

```
0 4 1 * * cd /home/<user>/smart-home-os && tailscale cert --cert-file certs/<pi-host>.<tailnet>.ts.net.crt --key-file certs/<pi-host>.<tailnet>.ts.net.key <pi-host>.<tailnet>.ts.net && docker restart home_gateway
```

## 5. Move the database (dump/restore, don't copy `volumes/`)

The postgres data dir isn't guaranteed portable from x86_64 to arm64, so use a logical dump. You don't need Redis: the twin rebuilds itself from retained MQTT messages.

On the **PC** (PowerShell; use `-f` rather than `>`, because PowerShell redirection corrupts binary output):
```powershell
docker exec home_postgres pg_dump -U <DB_USER> -Fc -f /tmp/home_os.dump home_os
docker cp home_postgres:/tmp/home_os.dump .\home_os.dump
scp .\home_os.dump <user>@<pi-host>:~/smart-home-os/
```

On the **Pi**:
```sh
docker compose up -d postgres            # creates an empty home_os
docker cp home_os.dump home_postgres:/tmp/
docker exec home_postgres pg_restore -U <DB_USER> -d home_os --no-owner /tmp/home_os.dump
docker exec home_postgres psql -U <DB_USER> -d home_os -c "select * from alembic_version"   # expect the current head
```

The dump includes `alembic_version`, so don't run migrations afterwards (`alembic current` should just report the head).

## 6. Build and start

```sh
docker compose up -d --build     # first build on a Pi 4 is slow (~10–20 min): npm ci + vite build + uv sync
docker compose ps
docker compose logs -f gateway   # look for MQTT connected + bridge/devices received
```

Then open `https://<pi-host>.<tailnet>.ts.net:8000` and log in with your existing account.

**Stop the stack on the PC** (`docker compose down`) before or right after this. Two gateways on the same broker both work, but agents/UIs would be split across two databases.

## 7. Things that change with the host

- **Spotify:** the redirect URI points at the host. Register `https://<pi-host>.<tailnet>.ts.net:8000/...` (same path as today) in the Spotify developer app and update `SPOTIFY_REDIRECT_URI` in the Pi's `.env`.
- **Bookmarks / phone home-screen shortcut:** the URL changes from the PC's address to the Pi's.
- Whisper's `tiny.en` model is downloaded on first voice request (needs internet once). Expect a few seconds of transcription per utterance on the Pi's CPU.

## 8. Updating later

```sh
cd ~/smart-home-os && git pull
docker compose up -d --build agent      # only if agent code changed; build one service at a time
docker compose up -d --build gateway    # also restarts the agent (~40 s while Whisper loads)
```

If the pull includes a new Alembic migration, back up and apply it with the new image before swapping containers (the procedure is under Migrations in [CLAUDE.md](../CLAUDE.md)). The current head is listed there too.

To avoid slow builds on the Pi you can cross-build on the PC with `docker buildx build --platform linux/arm64 ...` and push to a registry, but building on the Pi is simpler and fine for a solo project.

## 9. Backups

- **Pi, 03:00 nightly:** `/usr/local/bin/smarthome-backup.sh` (root cron) writes `~/backups/smarthome-YYYY-MM-DD.tar.gz` and keeps 14 days. Its log is `/var/log/smarthome-backup.log`. Each bundle contains `smarthome/home_os.dump` (every table, including routines, their run history and the sensor history, but without the rows of `history_readings`) + `.env`, `zigbee2mqtt/` (data dir, no logs), `mosquitto/`, `pihole/` (Teleporter zip), and `radicale/` (calendar events as `.ics` files; restore them into `volumes/radicale/collections/` with the container stopped, see [radicale/README.md](../radicale/README.md)). Health progress photos aren't in the bundle: they're mirrored to `~/backups/health_photos/` (only new files are written; one deleted in the app moves to `health_photos-deleted/<date>/` and is gone after 14 days). They're encrypted, so restoring them needs the same `.env` (`JWT_SECRET_KEY`); copy them back to `volumes/health_photos/`.
- **What a restore won't bring back:** the 5-minute sensor readings (the last 30 days of detail). `history_readings` is restored empty and fills up again. Events, gaps and hourly and daily summaries are restored. The time between the backup and the restore shows as a gap. Back up before a migration with a full `pg_dump`, not this script.
- **Deleted home/away history** stays in older backups until they expire (14 days on the Pi, 30 on the PC). Restoring one brings it back.
- **Before re-installing the script,** create `/etc/smarthome-os.conf` (see section 10, step 7), compare the installed copy (`diff /usr/local/bin/smarthome-backup.sh deploy/pi/smarthome-backup.sh`) and keep a copy of it. Running it by hand replaces that day's bundle.
- **PC, at logon + 09:00:** the Task Scheduler task "SmartHome Backup Pull" runs `<pc-backup-dir>\pull-backups.ps1`, which copies new bundles and keeps 30 days. It logs to `pull.log` in the same folder.
- **Docker cleanup, Sundays 03:30:** `/usr/local/bin/docker-prune.sh` removes dangling images and build cache unused for 7+ days. Its log is `/var/log/docker-prune.log`.
- **Cert, 04:00 on the 1st:** `/usr/local/bin/renew-tailscale-cert.sh` restarts the gateway only if the cert changed. Its log is `/var/log/tailscale-cert-renew.log`.
- **Wi-Fi watchdog, every minute:** `/usr/local/bin/wifi-watchdog.sh` pings the router. While it fails and Wi-Fi is disconnected, it runs `nmcli con up preconfigured` every minute; after 5 failed minutes it restarts NetworkManager; after 60 failed checks in a row it reboots (at most once every 12 hours). It logs only changes, to `/var/log/wifi-watchdog.log`.

## Wi-Fi

The Pi is on Wi-Fi only (Ethernet unplugged) with a weak signal (about -69 dBm). In November 2026 the router dropped it and NetworkManager didn't reconnect, so it was off the LAN and Tailscale for about 20 hours while routines kept running locally. Wi-Fi power saving (which brcmfmac turns on at every boot) also made pings take 1–2.5 s. Fixes:
- [deploy/pi/networkmanager-wifi.conf](../deploy/pi/networkmanager-wifi.conf) → `/etc/NetworkManager/conf.d/99-smarthome-wifi.conf`: power saving off, unlimited reconnect retries. The `preconfigured` connection also has both set directly (`nmcli con modify preconfigured 802-11-wireless.powersave 2 connection.autoconnect-retries 0`). Check with `journalctl -k -b | grep "power save"`, which should end with "disabled".
- [deploy/pi/journald-persistent.conf](../deploy/pi/journald-persistent.conf) → `/etc/systemd/journald.conf.d/persistent.conf`: logs survive reboots (capped at 50 MB), so `journalctl -b -1` shows what happened before a restart.
- The watchdog above. NetworkManager alone isn't enough: on 2026-11-27 the router rejected the Pi's associations on 5 GHz (`CTRL-EVENT-ASSOC-REJECT status_code=16`), NetworkManager took that as a wrong password (`failed (reason 'no-secrets')`) and stopped trying, despite unlimited retries, for 90 minutes until a power cycle. Hence the watchdog's own reconnects. It used to reboot after 20 failed checks, up to once an hour. On 2026-11-30 that meant three reboots in under three hours; each was followed by another long outage, and each stopped Zigbee and the routines.
- Locked to 2.4 GHz (`nmcli con modify preconfigured 802-11-wireless.band bg`): the 5 GHz signal at the Pi is weaker (42% vs 53%) and that's where every rejection was. Zigbee2MQTT is on its default channel 11, which doesn't overlap the router's Wi-Fi channel 6. Undo with `802-11-wireless.band ""`.

An Ethernet cable would remove the problem at the root.

## Container DNS

The gateway and agent get their DNS servers from `docker-compose.yml`: `CONTAINER_DNS` from `.env` (git-ignored; keep the real value out of the repo), then 1.1.1.1. Without that, Docker copies the Pi's `/etc/resolv.conf` when a container starts. After the 06:05 reboot on 2026-11-30 that file had no servers yet, so both containers had no internet DNS for 7 hours: the assistant said "Connection error", and notifications and Spotify couldn't work. The status check still passed, because it doesn't test internet access.

- To check: `docker exec home_agent cat /etc/resolv.conf` should have an `ExtServers` line, not `NO EXTERNAL NAMESERVERS DEFINED`. Test DNS inside the containers, not only on the Pi.
- After changing `CONTAINER_DNS`, recreate both (a restart isn't enough): `docker compose up -d --no-deps --no-build gateway agent`.

## Zigbee2MQTT and the SD card

Big writes to the SD card make Zigbee drop out. On 2026-11-29 it happened six times: during gateway and agent builds, while copying a 200 MB file at 3 MB/s, and during `docker load`. Each time the USB stick dropped the link (`ERROR_EXCEEDED_MAXIMUM_ACK_TIMEOUT_COUNT`) and Z2M restarted. Zigbee was down for anything from several seconds to nearly 5 minutes (17:29:15 to 17:34:06, while an image was loading and syncing).

- **It's the card, not the CPU.** The Pi was 97% idle over 32 hours, and 57–98% idle in the minute before one drop. Writes to the card (Samsung, made in 2021) averaged 234 ms, including time queued. Loading and syncing a 200 MB image took over 7 minutes.
- **Likely cause (not proven):** Z2M saves its device database with `fsyncSync`, which stops the whole program until the card has written it. Behind a backlog of other writes that takes too long, and Z2M can't answer the stick. Its log was silent for 8–22 s before the four drops checked.
- **Proper fix: move the Pi to a USB SSD** (or at least a new, fast card).

Z2M also runs with priority. It's harmless but **doesn't stop the drops**: four of the six came after it was installed. [deploy/pi/zigbee2mqtt-priority.conf](../deploy/pi/zigbee2mqtt-priority.conf):
```
sudo install -D -m 644 ~/smart-home-os/deploy/pi/zigbee2mqtt-priority.conf /etc/systemd/system/zigbee2mqtt.service.d/priority.conf
sudo systemctl daemon-reload && sudo systemctl restart zigbee2mqtt
```
`systemctl show zigbee2mqtt -p NRestarts` counts the drops since the last manual restart. Building on another machine isn't enough by itself, because copying and loading the image also writes to the card.

Z2M logs at `info`. `debug` writes about 11 MB an hour, which leaves only a few hours of system log. For a device that won't pair, turn it on for a while: publish `{"options":{"advanced":{"log_level":"debug"}}}` to `zigbee2mqtt/bridge/request/options` (no restart needed), then set it back to `info`. Join attempts show up as `ezspTrustCenterJoinHandler`.

## Zigbee2MQTT converters

Z2M loads extra device definitions from `data/external_converters/`, and they win over its built-in ones. Ours are in [deploy/pi/z2m-converters/](../deploy/pi/z2m-converters/):
- `thirdreality-night-light.cjs` (3RSNL02043Z): adds the built-in motion routine, cooldown, warmth and hue/saturation; stops settings reports from clearing motion; reads brightness and colour when the light is set up. Its header has the details.

Install or update (restarting Z2M makes Zigbee unavailable for a short while, and device states are re-sent, so don't do it during pairing or a firmware update):
```
Z=/home/zigbee2mqtt/zigbee2mqtt/data/external_converters
sudo install -d -o zigbee2mqtt -g zigbee2mqtt $Z
sudo install -o zigbee2mqtt -g zigbee2mqtt -m 644 ~/smart-home-os/deploy/pi/z2m-converters/*.cjs $Z/
sudo systemctl restart zigbee2mqtt
journalctl -u zigbee2mqtt -b | grep -E "external converter|Successfully configured" | tail
```
A converter that fails to load is renamed to `.invalid` and Z2M carries on with its built-in definition. To undo, delete the file and restart Z2M. After a Z2M update, check whether the built-in definition has caught up. The nightly backup includes this folder.

## 10. Restore after a dead SD card

1. Flash Raspberry Pi OS Lite **64-bit**, hostname `<pi-host>`, user `<user>`, and enable SSH. Install Tailscale (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`). Remove the old `<pi-host>` machine in the Tailscale admin first, so the name doesn't become `<pi-host>-1`.
2. Copy the newest bundle from `<pc-backup-dir>\` to the Pi and unpack it: `mkdir ~/restore && tar -xzf smarthome-*.tar.gz -C ~/restore`.
3. **Mosquitto:** `sudo apt install mosquitto`, `sudo cp -a ~/restore/mosquitto/. /etc/mosquitto/`, `sudo systemctl restart mosquitto`.
4. **Zigbee2MQTT:** install it per its docs (Node.js, clone into `/home/zigbee2mqtt/zigbee2mqtt`, systemd unit). **Before first start**, copy `~/restore/zigbee2mqtt/.` into its `data/` dir and `chown -R zigbee2mqtt:` it. Same coordinator stick means no re-pairing.
5. **Pi-hole:** install it (`curl -sSL https://install.pi-hole.net | bash`), then import with `sudo pihole-FTL --teleporter ~/restore/pihole/*.zip`.
6. **Stack:** run sections 1, 3, 4 and 6 above: Docker, clone, cert. Use `cp ~/restore/smarthome/.env ~/smart-home-os/.env` instead of copying from the PC. Before `up --build`, restore the DB as in section 5, with `~/restore/smarthome/home_os.dump` as the dump file.
7. Re-create the cron jobs. The scripts are kept in the repo under [deploy/pi/](../deploy/pi/) and read host values from `/etc/smarthome-os.conf`. Create it first with `sudo install -m 644 deploy/pi/smarthome-os.conf.example /etc/smarthome-os.conf`, then set `OWNER` and `TLS_HOST` in it. Then `sudo install -m 755 deploy/pi/*.sh /usr/local/bin/` and `sudo crontab -e`:
   ```
   0 4 1 * * /usr/local/bin/renew-tailscale-cert.sh
   0 3 * * * /usr/local/bin/smarthome-backup.sh
   30 3 * * 0 /usr/local/bin/docker-prune.sh
   * * * * * /usr/local/bin/wifi-watchdog.sh
   ```
   If the Pi is still on Wi-Fi, install the two config files from the Wi-Fi section too, then `sudo systemctl restart systemd-journald` and reconnect (`sudo nmcli con up preconfigured`). Also install the Zigbee2MQTT priority file (see "Zigbee2MQTT and the SD card").
8. Optional: add `cgroup_enable=memory` to `/boot/firmware/cmdline.txt` so the agent's 1G limit is enforced.
9. Optional, the Spotify speaker (see section 11): it isn't in the backup bundle. Recreate `/etc/soloist/api_key` and `~/soloist`, then re-pair.

## 11. Spotify speaker ("Bedroom Speakers")

Spotify Soloist, Spotify's official headless Connect client, plays to the 3.5mm jack, which is cabled to the bedroom speakers. It's independent of this repo and of the app's compose stack:

- **Files:** `~/soloist` on the Pi (a compose project named `soloist`). Its `README.md` covers start, logs, re-pairing and rebuilding.
- **API key:** `/etc/soloist/api_key` (root, 0600), from the Spotify for Developers dashboard.
- **State:** the docker volume `soloist_soloist_data` holds the binary, the saved Spotify session and the cache.
- **Updates:** each Soloist build expires after 90 days. The container restarts and downloads the new build on its own.
- **Why a container:** Soloist needs glibc 2.38, and Debian 12 has 2.36. The image is Debian 13, about 100 MB. It uses about 35 MB of RAM and about 8% of one core while playing.
- **Audio:** the ALSA `PCM` control is pinned at 0 dB (`alsactl store`). Use Spotify's volume.
- **App side:** nothing to configure. The device stays in `/me/player/devices` while idle, so the agent and routines (the "Play music" action) can start it by name ("Bedroom Speakers") with no phone or PC open.
