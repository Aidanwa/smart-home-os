# smart-home-os

A self-hosted smart home hub that runs on one Raspberry Pi. It controls Zigbee devices through Zigbee2MQTT and has a web app you can install on a phone. It also has an assistant you can talk to, routines, and private health tracking and a calendar for each person. Nothing depends on a vendor cloud except the assistant's LLM, Spotify and web push.

## What it does

- **Devices:** lights, plugs, sensors, remotes and groups, with live state, warmth and colour, firmware updates and a floor plan of the rooms.
- **Routines:** triggers on time, sunrise/sunset, sensors and buttons, room occupancy, who's home (via iPhone Shortcuts) and calendar events, with conditions. Actions include fades, Spotify, notifications and asking the assistant. Day curves shift lights' warmth and brightness through the day.
- **Assistant:** an LLM agent (OpenAI) that controls the house, writes routines and plays music, from chat, voice or Siri. It acts as the signed-in person, with the same permissions.
- **Health:** weigh-ins from a Bluetooth smart scale, workouts, activity from the iPhone Health app, drinks, daily check-ins, an encrypted journal and progress photos, and a weekly recap. It's off by default, and each person only ever sees their own data.
- **Calendar:** a private CalDAV calendar per person, synced with the iPhone's Calendar app, with birthdays imported from Contacts.
- **History:** a record of sensor readings, energy use and what changed what, kept on the hub.
- **Accounts:** admins and members, with access set per room or device.

## How it's built

FastAPI gateway (API, React app, scheduler), an agent service, Postgres, Redis and Radicale in Docker Compose. Mosquitto and Zigbee2MQTT run on the host, and remote access goes through Tailscale. Diagram: [docs/architecture.md](docs/architecture.md).

- Backend: Python 3.12, uv workspace, SQLAlchemy and Alembic
- Frontend: React 19, Vite, TypeScript, Tailwind, shadcn
- Hardware: Raspberry Pi 4 (64-bit OS), a Zigbee USB coordinator, optionally an Etekcity ESF-551 scale

## Running it

You need a 64-bit Pi (or any Linux box) with Docker, Mosquitto and Zigbee2MQTT, and Tailscale for HTTPS.

1. `cp .env.example .env` and fill it in. Every variable is described there. Keep `JWT_SECRET_KEY` safe: it also encrypts stored secrets.
2. Put a TLS cert pair in `certs/`, named by `TLS_HOST` (`tailscale cert` makes one).
3. Build one service at a time (`docker compose build gateway`, then `agent`, then `radicale`), then run `docker compose up -d`.
4. Open `https://<your host>:8000` and create the first account, which becomes the admin.

Full setup, backups and restore: [docs/raspberry-pi.md](docs/raspberry-pi.md).

## Docs

- [Running and managing it](docs/runningstuff.md)
- [The Raspberry Pi](docs/raspberry-pi.md): setup, restore, backups, Wi-Fi and Zigbee notes
- [iPhone Shortcuts](docs/iphone-shortcuts.md): Siri, arrive/leave, Health and Contacts
- [Calendar](docs/calendar.md)
- [Roadmap](docs/todo.md)
- [CLAUDE.md](CLAUDE.md): detailed internals and conventions

This is a personal project, built for one household. Issues and ideas are welcome, but expect rough edges.

MIT licensed.
