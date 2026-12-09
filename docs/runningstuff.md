# Running and managing it

Production is the Pi at `https://<pi-host>.<tailnet>.ts.net:8000`. Setup and restore: [raspberry-pi.md](raspberry-pi.md). Deploy rules (build one service at a time, Zigbee and disk writes, migrations): CLAUDE.md, "Running and deploying".

## From the PC

These run in PowerShell over SSH (Tailscale, key auth). One-time: add the alias to `C:\Users\<user>\.ssh\config` (the backup pull uses it too), then check with `ssh smarthome-pi hostname`.

```
Host smarthome-pi
  HostName <pi-host>
  User <user>
```

**Status and logs**

```powershell
ssh smarthome-pi "cd ~/smart-home-os && docker compose ps"                       # containers + uptime
ssh smarthome-pi "docker stats --no-stream"                                      # CPU / memory per container
ssh smarthome-pi "cd ~/smart-home-os && docker compose logs --tail 100 gateway"  # or agent / radicale / postgres / redis
ssh -t smarthome-pi "cd ~/smart-home-os && docker compose logs -f --tail 50 gateway"   # follow; Ctrl+C to stop
ssh smarthome-pi "docker exec home_gateway sh -c 'cd /app/shared && uv run --no-sync alembic current'"   # DB migration head
ssh smarthome-pi "systemctl is-active mosquitto zigbee2mqtt pihole-FTL tailscaled"     # host services
ssh smarthome-pi "systemctl show zigbee2mqtt -p NRestarts"                       # Zigbee drops since last restart
ssh smarthome-pi "df -h / && free -h"                                            # disk and memory
```

**Restart, stop, start**

```powershell
ssh smarthome-pi "cd ~/smart-home-os && docker compose restart gateway"   # one service (restarting the gateway also restarts the agent)
ssh smarthome-pi "cd ~/smart-home-os && docker compose stop"              # app down, containers and data kept
ssh smarthome-pi "cd ~/smart-home-os && docker compose up -d"             # back up, no rebuild
```

Never run `docker compose down -v`: `-v` deletes the volumes, i.e. the database. Containers stopped on purpose stay stopped through a reboot (`unless-stopped`). Routines pause while the gateway is down; a time-based run missed during a restart still runs if the gateway is back within its catch-up window, otherwise it's logged as missed.

**Deploy** (push first; warn before building, see CLAUDE.md)

```powershell
git push
ssh smarthome-pi "cd ~/smart-home-os && git pull && docker compose build agent && docker compose up -d --no-deps agent"   # only if agent code changed
ssh smarthome-pi "cd ~/smart-home-os && git pull && docker compose up -d --build gateway"   # also restarts the agent (~40 s)
```

If the pull includes a migration, follow CLAUDE.md, Migrations, instead.

**Host services, speaker, backups, reboot** (`-t` because `sudo` asks for a password)

```powershell
ssh -t smarthome-pi "sudo systemctl restart zigbee2mqtt"            # or mosquitto
ssh smarthome-pi "cd ~/soloist && docker compose restart"           # the 'Bedroom Speakers' Spotify device
ssh smarthome-pi "ls -lh ~/backups"                                 # nightly bundles (03:00, 14 kept)
ssh -t smarthome-pi "sudo /usr/local/bin/smarthome-backup.sh"       # back up now (replaces today's bundle)
ssh -t smarthome-pi "sudo reboot"                                   # containers come back by themselves
```

## Web push key

Notifications need `VAPID_PRIVATE_KEY` in `.env`. On a new install, run `sh deploy/pi/make-vapid-key.sh` on the Pi from the repo folder, then `docker compose up -d gateway`. Changing the key later means every phone has to turn notifications on again.

## Running the gateway on the host (rarely needed)

Run from the **repo root** (`shared` only imports when the root is on `sys.path`):

```powershell
uv run --package gateway uvicorn --app-dir services/gateway main:app --reload
```

`.env` uses Docker hostnames, so export `DATABASE_URL` / `REDIS_URL` etc. pointing at `localhost` (`shared/database/core.py` reads `os.environ`, not `.env`). The agent proxy targets `agent:8001`, which only resolves inside compose. The Vite dev server (`npm run dev`, port 5173) proxies to `http://localhost:8000`, but the Docker gateway is HTTPS: change the target to `https://localhost:8000` with `secure: false` to use it.

## Dependencies (uv workspace)

One root `uv.lock` and `.venv` cover every service: `uv add <pkg> --package gateway` (or `agent` / `shared`), then `uv sync` at the root. Services depend on `shared` through `[tool.uv.sources] shared = { workspace = true }`. `scale/` and `radicale/` pin their own `requirements.txt` (see their READMEs).
