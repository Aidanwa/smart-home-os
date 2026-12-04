# Scale service

Reads the Etekcity ESF-551 smart scale over the Pi's Bluetooth and sends each weigh-in to the gateway over MQTT. The gateway decides whose weigh-in it is and works out body composition (`services/gateway/health/`; CLAUDE.md, Health).

It lives outside `services/` on purpose: anything there is a uv workspace member, and its Bluetooth packages would change the shared `uv.lock`, so every image would reinstall its dependencies.

## How it works

- Bluetooth: the [etekcity-esf551-ble](https://github.com/ronnnnnnnnnnnnn/etekcity_esf551_ble) library (MIT) through the host's BlueZ. The container only gets BlueZ's D-Bus socket, so it needs no host network or extra privileges.
- Each weigh-in is written to a queue file (`volumes/scale/queue.json`), then published to `health/scale/raw` (QoS 1) as `{"id", "measured_at", "weight_kg", "impedance", "model"}`.
- It's resent every minute until the gateway acknowledges it on `health/scale/ack` with `{"id"}`, which happens once it's in the database. The gateway ignores repeats. Unacknowledged weigh-ins are dropped after 30 days.
- It never logs weights. Don't turn on DEBUG logging for `etekcity_esf551_ble`: the library logs raw frames there, which contain the weight.

## Setting it up

Running on the Pi since 2026-12-03. These are the steps for a new Pi or a new scale.

1. **Don't set the scale up in the Etekcity (VeSync) app first**: the app could hold the scale's Bluetooth connection.
2. **Bluetooth on the Pi**: `bluetoothctl show` should list a controller with `Powered: yes`. If not: `sudo systemctl enable --now bluetooth`, then `bluetoothctl power on`.
3. **A Mosquitto account for the scale** (not the gateway's):
   `sudo mosquitto_passwd /etc/mosquitto/passwd scale_user`, then `sudo systemctl reload mosquitto`. Put the name and password in `.env` as `SCALE_MQTT_USERNAME` / `SCALE_MQTT_PASSWORD`. Mosquitto has no ACLs here, so this account can read other topics too; it's a separate account so it can be revoked on its own.
4. **Build** (on the Pi; a build writes to the SD card, see CLAUDE.md about Zigbee): `docker compose --profile scale build scale`.
5. **Find the scale's address**: run `docker compose --profile scale run --rm scale python scale_service.py --discover` and step on the scale while it scans. Put the address in `.env` as `SCALE_ADDRESS`. Optionally set `SCALE_DISPLAY_UNIT=lb` (or `kg`).
6. **In the app**, each person who uses the scale turns on "I use the scale" in Health → Settings and enters their height, birth date and sex (for body composition) and a starting weight (so their first weigh-in can be matched).
7. **Test, with Aidan's OK** (Bluetooth scanning shares the Pi's radio with its Wi-Fi): check `systemctl show zigbee2mqtt -p NRestarts` and Wi-Fi first, then `docker compose --profile scale up -d scale` and `docker logs -f home_scale`. Step on the scale a few times, barefoot: each should log "Weigh-in received (with impedance)" and then "acknowledged". Watch Zigbee and Wi-Fi during and after. If scanning hurts Wi-Fi, try `SCALE_SCAN_MODE=passive`. A "device not found" connect error right after the scale wakes is harmless (the next advertisement gets through).

## Updating the library

Change the version in `requirements.in`, then regenerate the pinned file for the Pi:

```
uv pip compile scale/requirements.in --python-version 3.12 --python-platform aarch64-unknown-linux-gnu --generate-hashes -o scale/requirements.txt
```

Update `services/gateway/health/body_metrics.py` from the same version (and bump `FORMULA` in `health/scale.py` if the formulas changed).
