# The Raspberry Pi

Production runs on `<pi-host>`, a Pi 4 (4 GB, Debian 12 / Raspberry Pi OS Lite 64-bit, boots from a USB SSD, Wi-Fi only). It runs the compose stack in `~/smart-home-os`, plus host services: Mosquitto, Zigbee2MQTT, Pi-hole, Tailscale and Soloist. Everyday commands: [runningstuff.md](runningstuff.md). Deploys and migrations: CLAUDE.md.

## Hardware notes

- **64-bit only** (`uname -m` = `aarch64`): the Python wheels (ctranslate2, onnxruntime, asyncpg) don't exist for 32-bit.
- **Power:** the official 5 V/3 A supply. `vcgencmd get_throttled` should print `0x0`.
- **Storage:** a 250 GB SATA SSD in a USB enclosure, in a **black (USB 2) port**, with no SD card in the slot. See "Booting from the SSD".
- **Memory:** add `cgroup_enable=memory` to `/boot/firmware/cmdline.txt`, or the agent's 1 GB limit isn't enforced.

## Set up a Pi, or restore after a dead disk

Everything comes from the newest nightly bundle (`<pc-backup-dir>\` on the PC, or `~/backups` on the Pi).

1. Flash Raspberry Pi OS Lite **64-bit** straight onto the SSD (Raspberry Pi Imager on the PC, SSD in its USB enclosure), hostname `<pi-host>`, user `<user>`, SSH on. Install Tailscale (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`). Remove the old machine in the Tailscale admin first, so the name doesn't become `<pi-host>-1`.
2. Copy the bundle over and unpack it: `mkdir ~/restore && tar -xzf smarthome-*.tar.gz -C ~/restore`.
3. **Mosquitto:** `sudo apt install mosquitto`, `sudo cp -a ~/restore/mosquitto/. /etc/mosquitto/`, `sudo systemctl restart mosquitto`. It listens on `127.0.0.1:1883` (anonymous, local only) and `0.0.0.0:1884` (password auth). Containers reach it over the Docker bridge, so they must use 1884 and `<mqtt-user>`.
4. **Zigbee2MQTT:** install per its docs (Node.js, `/home/zigbee2mqtt/zigbee2mqtt`, systemd unit). **Before the first start**, copy `~/restore/zigbee2mqtt/.` into its `data/` and `chown -R zigbee2mqtt:` it. The same coordinator stick means no re-pairing. Install the priority file and converters (sections below).
5. **Pi-hole:** `curl -sSL https://install.pi-hole.net | bash`, then `sudo pihole-FTL --teleporter ~/restore/pihole/*.zip`.
6. **Docker:** `curl -fsSL https://get.docker.com | sh`, `sudo usermod -aG docker $USER` (log out and in), `sudo systemctl enable docker`.
7. **Repo and secrets:** `git clone <repo> ~/smart-home-os`, then `cp ~/restore/smarthome/.env ~/smart-home-os/.env`. **Keep `JWT_SECRET_KEY`**: it's the key for every stored secret, the health journal and photos. `VAPID_PRIVATE_KEY` must stay too, or every phone has to turn notifications on again (a new install with no key: `sh deploy/pi/make-vapid-key.sh`).
8. **Cert:** `sudo tailscale cert --cert-file certs/<pi-host>.<tailnet>.ts.net.crt --key-file certs/<pi-host>.<tailnet>.ts.net.key <pi-host>.<tailnet>.ts.net && sudo chown $USER certs/*`. `TLS_HOST` in `.env` names this pair.
9. **Database:** `docker compose up -d postgres`, then
   ```sh
   docker cp ~/restore/smarthome/home_os.dump home_postgres:/tmp/
   docker exec home_postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner /tmp/home_os.dump'
   ```
   The dump includes `alembic_version`, so don't run migrations afterwards. Redis needs nothing: the twin rebuilds from MQTT.
10. **Files:** copy `~/restore/radicale/collections` to `volumes/radicale/` and the photo mirror (`~/backups/health_photos` or the PC copy) to `volumes/health_photos/`.
11. **Build and start, one service at a time** (`docker compose build gateway`, then `agent`, then `radicale`, then `docker compose up -d`). The first build takes 10–20 minutes. Watch `docker compose logs -f gateway` for the MQTT connection and `bridge/devices`.
12. **Scheduled jobs:** `sudo install -m 644 deploy/pi/smarthome-os.conf.example /etc/smarthome-os.conf`, set `OWNER` and `TLS_HOST` in it, then `sudo install -m 755 deploy/pi/*.sh /usr/local/bin/` and `sudo crontab -e`:
    ```
    0 4 1 * * /usr/local/bin/renew-tailscale-cert.sh
    0 3 * * * /usr/local/bin/smarthome-backup.sh
    30 3 * * 0 /usr/local/bin/docker-prune.sh
    * * * * * /usr/local/bin/wifi-watchdog.sh
    ```
    While on Wi-Fi, also install the two config files under "Wi-Fi", then `sudo systemctl restart systemd-journald` and `sudo nmcli con up preconfigured`.
13. **Optional:** the scale ([scale/README.md](../scale/README.md)) and the Spotify speaker (below), which isn't in the bundle.

After a new host name, the Spotify redirect URI (`SPOTIFY_REDIRECT_URI`, and the Spotify developer app) and phone bookmarks need updating.

## Scheduled jobs and backups

| When | Script (`/usr/local/bin`) | What | Log (`/var/log`) |
|---|---|---|---|
| 03:00 daily | `smarthome-backup.sh` | Bundle to `~/backups/smarthome-YYYY-MM-DD.tar.gz`, 14 kept | `smarthome-backup.log` |
| 03:30 Sundays | `docker-prune.sh` | Dangling images and build cache unused 7+ days | `docker-prune.log` |
| 04:00 on the 1st | `renew-tailscale-cert.sh` | Renews the 90-day cert; restarts the gateway only if it changed | `tailscale-cert-renew.log` |
| every minute | `wifi-watchdog.sh` | See "Wi-Fi" | `wifi-watchdog.log` (changes only) |
| PC, logon + 09:00 | Task "SmartHome Backup Pull" → `<pc-backup-dir>\pull-backups.ps1` | Copies new bundles, 30 kept | `pull.log` there |

- **A bundle holds** `smarthome/home_os.dump` (every table, but `history_readings` without rows) and `.env`, `zigbee2mqtt/` (data dir, no logs, includes the converters), `mosquitto/`, `pihole/` (Teleporter zip) and `radicale/` (`.ics` files, no cache).
- **Health photos** aren't in the bundle: they're mirrored to `~/backups/health_photos/` (new files only; one deleted in the app moves to `health_photos-deleted/<date>/` for 14 days). They're encrypted, so restoring needs the same `JWT_SECRET_KEY`.
- **A restore loses** the 5-minute sensor readings (restored empty; events, gaps and summaries come back) and shows the time since the backup as a gap. Before a migration, take a full `pg_dump` instead (CLAUDE.md, Migrations).
- **Deleted home/away history** stays in older bundles until they expire (14 days on the Pi, 30 on the PC).
- **Before re-installing a script,** diff it against the installed copy and keep that copy. Running the backup by hand replaces that day's bundle.

## Wi-Fi

The Pi is on Wi-Fi only, with a weak signal (about -69 dBm). In November 2026 it fell off the network for up to 20 hours at a time while routines kept running locally. What's in place:
- [deploy/pi/networkmanager-wifi.conf](../deploy/pi/networkmanager-wifi.conf) → `/etc/NetworkManager/conf.d/99-smarthome-wifi.conf`: power saving off (it made pings take 1–2.5 s), unlimited reconnect retries. The `preconfigured` connection has both set directly too (`nmcli con modify preconfigured 802-11-wireless.powersave 2 connection.autoconnect-retries 0`). `journalctl -k -b | grep "power save"` should end with "disabled".
- [deploy/pi/journald-persistent.conf](../deploy/pi/journald-persistent.conf) → `/etc/systemd/journald.conf.d/persistent.conf`: logs survive reboots (50 MB cap), so `journalctl -b -1` shows what happened before one.
- **Locked to 2.4 GHz** (`nmcli con modify preconfigured 802-11-wireless.band bg`; undo with `""`): 5 GHz was weaker at the Pi, and every association rejection was there. Zigbee is on channel 11, clear of the router's channel 6.
- **The watchdog**, because NetworkManager alone gives up: a rejected association (`status_code=16`) looks like a wrong password (`no-secrets`), and it stopped trying for 90 minutes despite unlimited retries. While pings to the router fail and Wi-Fi is down, the watchdog runs `nmcli con up preconfigured` every minute, restarts NetworkManager after 5 failed minutes, and reboots after 60 failed checks in a row, at most once every 12 hours (a tighter limit caused three reboots in three hours on 2026-11-30).

An Ethernet cable would fix this at the root.

## Container DNS

The gateway and agent take their DNS servers from `docker-compose.yml`: `CONTAINER_DNS` from `.env` (keep the real value out of the repo), then 1.1.1.1. Otherwise Docker copies the Pi's `/etc/resolv.conf` at container start, and after a reboot on 2026-11-30 that was still empty: seven hours with no internet DNS (assistant, notifications and Spotify down) while the status check passed.

- Check: `docker exec home_agent cat /etc/resolv.conf` should have an `ExtServers` line, not `NO EXTERNAL NAMESERVERS DEFINED`. Test DNS inside the containers, not only on the Pi.
- After changing `CONTAINER_DNS`, recreate both (a restart isn't enough): `docker compose up -d --no-deps --no-build gateway agent`.

## Booting from the SSD

Since 2026-12-09 the Pi boots from the SSD. It was cloned from the SD card with [rpi-clone](https://github.com/geerlingguy/rpi-clone) (`/usr/local/sbin`), which gives the copy its own PARTUUIDs and fixes `cmdline.txt` and `fstab` to match. The bootloader's default boot order (SD, then USB) needs no change while the slot is empty.

- **USB 2, not USB 3.** In a blue (USB 3) port the SSD knocked the 2.4 GHz Wi-Fi off within a minute (USB 3 gives off 2.4 GHz noise); it came back as soon as the SSD was unplugged. On USB 2 it reads about 31 MB/s with no Wi-Fi loss, plenty for this workload. To try USB 3 again, use an extension cable of 30 cm or more to move the SSD away from the Pi, and watch the Wi-Fi.
- **The old SD card** is kept as a fallback, frozen at the switch. Booting from it rolls back everything since, so restore from a bundle instead unless the SSD has died.
- **TRIM isn't active:** the enclosure reports no discard support (`lsblk --discard /dev/sda` shows 0), so `fstrim.timer` does nothing yet. Usually fixed with a udev rule setting `provisioning_mode=unmap`. Not urgent while the disk is mostly empty.
- Check: `findmnt /` should show `/dev/sda2`; `journalctl -k -b | grep -iE "usb .*reset|I/O error"` should be empty.
- Stopping containers with `docker stop` before a reboot keeps them stopped after it (`unless-stopped`); `docker start` them, or use `docker compose` to stop instead.

## Zigbee2MQTT and disk writes

Big writes to the old SD card made Zigbee drop out. On 2026-11-29 it happened six times, during builds, `docker load` and a 200 MB copy: the USB stick dropped the link (`ERROR_EXCEEDED_MAXIMUM_ACK_TIMEOUT_COUNT`), Z2M restarted, and Zigbee was down from seconds to nearly 5 minutes.

- **It was the card, not the CPU.** The Pi was mostly idle before each drop; writes averaged 234 ms; loading a 200 MB image took over 7 minutes.
- **Likely cause (not proven):** Z2M saves its database with `fsyncSync`, which blocks it until the disk catches up, so it can't answer the stick. Its log was silent for 8–22 s before each drop checked.
- **The SSD should fix it** (2026-12-09), but no build has run on it yet. After the first few builds, compare `NRestarts` before and after; once they pass without a drop, drop the warning in CLAUDE.md.
- `systemctl show zigbee2mqtt -p NRestarts` counts drops since the last manual restart.

Z2M also runs with raised priority. It's harmless but **doesn't stop the drops**. [deploy/pi/zigbee2mqtt-priority.conf](../deploy/pi/zigbee2mqtt-priority.conf):
```
sudo install -D -m 644 ~/smart-home-os/deploy/pi/zigbee2mqtt-priority.conf /etc/systemd/system/zigbee2mqtt.service.d/priority.conf
sudo systemctl daemon-reload && sudo systemctl restart zigbee2mqtt
```

Z2M logs at `info`; `debug` writes about 11 MB an hour. To debug pairing, publish `{"options":{"advanced":{"log_level":"debug"}}}` to `zigbee2mqtt/bridge/request/options` (no restart), then set it back. Join attempts show as `ezspTrustCenterJoinHandler`.

## Zigbee2MQTT converters

Z2M loads extra device definitions from `data/external_converters/`, which win over its built-in ones. Ours are in [deploy/pi/z2m-converters/](../deploy/pi/z2m-converters/); each file's header says what it adds (currently the Third Reality night light, 3RSNL02043Z).

Install or update (Z2M restarts and re-sends device states, so not during pairing or a firmware update):
```
Z=/home/zigbee2mqtt/zigbee2mqtt/data/external_converters
sudo install -d -o zigbee2mqtt -g zigbee2mqtt $Z
sudo install -o zigbee2mqtt -g zigbee2mqtt -m 644 ~/smart-home-os/deploy/pi/z2m-converters/*.cjs $Z/
sudo systemctl restart zigbee2mqtt
journalctl -u zigbee2mqtt -b | grep -E "external converter|Successfully configured" | tail
```
A converter that fails to load is renamed `.invalid` and Z2M uses its built-in definition. To undo, delete the file and restart. After a Z2M update, check whether the built-in definition has caught up.

## Spotify speaker ("Bedroom Speakers")

Spotify Soloist, Spotify's headless Connect client, plays to the 3.5 mm jack wired to the bedroom speakers. It's independent of this repo:
- **Files:** `~/soloist` (compose project `soloist`); its `README.md` covers start, logs, re-pairing and rebuilding. API key in `/etc/soloist/api_key` (root, 0600). State (binary, session, cache) in the volume `soloist_soloist_data`. None of it is in the backup bundle.
- **Updates:** each build expires after 90 days; the container downloads the new one by itself.
- **Why a container:** it needs glibc 2.38 (Debian 12 has 2.36). Debian 13 image, ~100 MB; ~35 MB RAM and ~8% of a core while playing.
- **Audio:** the ALSA `PCM` control is pinned at 0 dB (`alsactl store`); use Spotify's volume.
- **App side:** nothing to configure. It stays in `/me/player/devices` while idle, so the agent and routines can start it by name.
