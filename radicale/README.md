# Radicale (hub calendar)

The CalDAV server behind the calendar ([docs/calendar.md](../docs/calendar.md)). It's a compose service, `radicale`, with no published port: phones reach it through the gateway at `https://<pi-host>.<tailnet>.ts.net:8000/dav/`, and the gateway checks their calendar passwords.

- **Data:** `volumes/radicale/collections/collection-root/<user id>/<calendar>/*.ics`, one file per event. It's in the nightly backup bundle.
- **Config:** [config](config). `owner_only` rights: each person sees only their own folder. `personal` and `birthdays` are made the first time someone connects.
- **Logs:** `docker logs home_radicale` (warnings only).

## Updating Radicale

Its packages are pure Python, pinned with hashes. Change the version in `requirements.in`, then:

```
uv pip compile radicale/requirements.in --generate-hashes --python-version 3.12 --python-platform aarch64-unknown-linux-gnu -o radicale/requirements.txt
```

Read the changelog first (storage format and config changes), then on the Pi: `docker compose build radicale && docker compose up -d radicale`. It's a small build, but it's still a big disk write: see CLAUDE.md about Zigbee before building.

## Restoring

Stop it (`docker compose stop radicale`), replace `volumes/radicale/collections` with the copy from the backup bundle, then `docker compose up -d radicale`. The entrypoint fixes the owner.
