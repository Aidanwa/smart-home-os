"""Scale service: listens for the Etekcity ESF-551 smart scale on the Pi's Bluetooth and sends each
weigh-in to the gateway over MQTT. See scale/README.md.

- Bluetooth goes through the host's BlueZ (its D-Bus socket is mounted into the container); the
  library (etekcity-esf551-ble) connects when the scale wakes up and reports the final, stable
  reading: weight in kg and, when measured barefoot, impedance.
- Each weigh-in gets an id and is written to a small queue file first, then published to
  health/scale/raw (QoS 1). It stays queued, resent every minute, until the gateway answers on
  health/scale/ack with that id (sent once it's in the database). So nothing is lost while the
  gateway or the broker is down; the gateway ignores repeats.
- It never logs weights or impedance.

Environment: SCALE_ADDRESS (the scale's Bluetooth address; run with --discover to find it),
SCALE_MQTT_HOST/PORT/USERNAME/PASSWORD, SCALE_DISPLAY_UNIT (lb | kg; unset = leave the scale's own),
SCALE_SCAN_MODE (active | passive), SCALE_ADAPTER (e.g. hci0), SCALE_QUEUE (queue file path).
"""
import asyncio
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiomqtt
from etekcity_esf551_ble import (IMPEDANCE_KEY, WEIGHT_KEY, BluetoothScanningMode, ESF551Scale, ScaleData,
                                 WeightUnit, detect_model)

RAW_TOPIC = "health/scale/raw"
ACK_TOPIC = "health/scale/ack"
RESEND_S = 60
KEEP_S = 30 * 86400  # give up on a weigh-in nobody acknowledged after 30 days
MAX_QUEUED = 500

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
# The library logs raw frames (which contain the weight) at DEBUG: never turn that on.
logging.getLogger("etekcity_esf551_ble").setLevel(logging.INFO)
logging.getLogger("bleak").setLevel(logging.WARNING)
log = logging.getLogger("scale")


class Queue:
    """Weigh-ins not yet acknowledged, kept in a JSON file (a few hundred bytes each)."""

    def __init__(self, path: Path):
        self.path = path
        self.items: dict[str, dict] = {}
        try:
            for item in json.loads(path.read_text()):
                self.items[item["id"]] = item
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error(f"Queue file unreadable, starting empty ({type(e).__name__})")
        self._prune()

    def _prune(self):
        cutoff = time.time() - KEEP_S
        for k in [k for k, v in self.items.items() if v.get("queued_at", 0) < cutoff]:
            del self.items[k]
        while len(self.items) > MAX_QUEUED:
            del self.items[next(iter(self.items))]

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(self.items.values())))
        tmp.replace(self.path)

    def add(self, item: dict):
        self.items[item["id"]] = item
        self._prune()
        self._save()

    def ack(self, item_id: str) -> bool:
        if self.items.pop(item_id, None) is None:
            return False
        self._save()
        return True

    def pending(self) -> list[dict]:
        return list(self.items.values())


def _message(item: dict) -> str:
    return json.dumps({k: item[k] for k in ("id", "measured_at", "weight_kg", "impedance", "model")})


async def mqtt_loop(queue: Queue, wake: asyncio.Event):
    host = os.getenv("SCALE_MQTT_HOST", "host.docker.internal")
    port = int(os.getenv("SCALE_MQTT_PORT", "1884"))
    user, password = os.getenv("SCALE_MQTT_USERNAME") or None, os.getenv("SCALE_MQTT_PASSWORD") or None
    while True:
        try:
            async with aiomqtt.Client(hostname=host, port=port, username=user, password=password,
                                      identifier=f"scale-service-{uuid.uuid4().hex[:8]}") as client:
                log.info("Connected to MQTT")
                await client.subscribe(ACK_TOPIC, qos=1)

                async def sender():
                    while True:
                        for item in queue.pending():
                            await client.publish(RAW_TOPIC, _message(item), qos=1)
                        try:
                            await asyncio.wait_for(wake.wait(), timeout=RESEND_S)
                        except asyncio.TimeoutError:
                            pass
                        wake.clear()

                send_task = asyncio.create_task(sender())
                try:
                    async for message in client.messages:
                        try:
                            ack_id = str(json.loads(message.payload)["id"])
                        except Exception:
                            continue
                        if queue.ack(ack_id):
                            log.info("Weigh-in acknowledged by the gateway")
                finally:
                    send_task.cancel()
        except aiomqtt.MqttError as e:
            log.warning(f"MQTT connection lost ({e}); retrying in 5 s")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("MQTT loop failed; retrying in 5 s")
        await asyncio.sleep(5)


async def run(address: str):
    queue = Queue(Path(os.getenv("SCALE_QUEUE", "/data/queue.json")))
    if queue.pending():
        log.info(f"{len(queue.pending())} weigh-in(s) waiting from before; resending")
    wake = asyncio.Event()
    loop = asyncio.get_running_loop()

    def on_reading(data: ScaleData):
        weight = data.measurements.get(WEIGHT_KEY)
        if not isinstance(weight, (int, float)) or weight <= 0:
            return
        impedance = data.measurements.get(IMPEDANCE_KEY)
        item = {"id": str(uuid.uuid4()), "measured_at": datetime.now(timezone.utc).isoformat(),
                "weight_kg": float(weight), "impedance": int(impedance) if impedance else None,
                "model": "ESF-551", "queued_at": time.time()}
        queue.add(item)
        log.info(f"Weigh-in received ({'with' if item['impedance'] else 'without'} impedance); sending")
        loop.call_soon_threadsafe(wake.set)

    unit = {"lb": WeightUnit.LB, "kg": WeightUnit.KG}.get((os.getenv("SCALE_DISPLAY_UNIT") or "").lower())
    mode = BluetoothScanningMode.PASSIVE if os.getenv("SCALE_SCAN_MODE", "").lower() == "passive" else BluetoothScanningMode.ACTIVE
    scale = ESF551Scale(address, on_reading, display_unit=unit, scanning_mode=mode, adapter=os.getenv("SCALE_ADAPTER") or None)
    mqtt_task = asyncio.create_task(mqtt_loop(queue, wake))
    await scale.async_start()
    log.info("Listening for the scale")
    try:
        await mqtt_task
    finally:
        await scale.async_stop()


async def discover(seconds: int = 30):
    """Print Etekcity scales nearby (step on the scale to wake it while this runs)."""
    from bleak import BleakScanner
    found: dict[str, str] = {}

    def seen(device, adv):
        model = detect_model(adv.local_name, adv.manufacturer_data, device.address)
        if model is not None and device.address not in found:
            found[device.address] = str(model)
            print(f"Found {model} at {device.address} (signal {adv.rssi} dBm)", flush=True)

    print(f"Scanning for {seconds} s: step on the scale now to wake it up.", flush=True)
    async with BleakScanner(detection_callback=seen):
        await asyncio.sleep(seconds)
    if not found:
        print("No Etekcity scale seen. Is Bluetooth on (bluetoothctl show), and was the scale awake?")
    else:
        print("Put the address in .env as SCALE_ADDRESS=...")


def main():
    if "--discover" in sys.argv:
        asyncio.run(discover())
        return
    address = os.getenv("SCALE_ADDRESS", "").strip()
    if not address:
        log.error("SCALE_ADDRESS isn't set. Find it with: docker compose run --rm scale python scale_service.py --discover")
        sys.exit(2)
    asyncio.run(run(address))


if __name__ == "__main__":
    main()
