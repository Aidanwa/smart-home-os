#!/bin/sh
# Docker creates the bind-mounted ./volumes/radicale as root. Hand it to the radicale user once
# (only when needed, to spare the SD card), then run as that user.
set -e
mkdir -p /data/collections
if [ "$(stat -c %u /data)" != "5232" ]; then
    chown -R radicale:radicale /data
fi
exec su-exec radicale python -m radicale --config /etc/radicale/config
