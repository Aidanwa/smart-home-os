#!/bin/sh
# Wi-Fi watchdog. The Pi is on Wi-Fi only; when the router drops it, NetworkManager can fail
# to reconnect and the Pi stays off the network (routines keep running locally, the site
# and Tailscale don't).
# Every minute: ping the default gateway. After FAIL_RESTART straight failures, restart
# NetworkManager; after FAIL_REBOOT, reboot (at most once per REBOOT_GAP_S).
# Logs only on changes. Run from root's crontab; logs to /var/log/wifi-watchdog.log.
set -u
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG=/var/log/wifi-watchdog.log
STATE=/var/lib/wifi-watchdog
FAIL_RESTART=5
FAIL_REBOOT=20
REBOOT_GAP_S=21600

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }

mkdir -p "$STATE"
fails=$(cat "$STATE/fails" 2>/dev/null || echo 0)

gw=$(ip -4 route show default 2>/dev/null | awk '/default/ {print $3; exit}')
if [ -n "$gw" ] && ping -c 3 -W 2 -q "$gw" >/dev/null 2>&1; then
    [ "$fails" -gt 0 ] && log "gateway $gw reachable again after $fails failed check(s)"
    echo 0 > "$STATE/fails"
    exit 0
fi

fails=$((fails + 1))
echo "$fails" > "$STATE/fails"
[ "$fails" -eq 1 ] && log "gateway ${gw:-<no default route>} unreachable"

if [ "$fails" -eq "$FAIL_RESTART" ]; then
    log "restarting NetworkManager"
    systemctl restart NetworkManager
elif [ "$fails" -ge "$FAIL_REBOOT" ]; then
    now=$(date +%s)
    last=$(cat "$STATE/last-reboot" 2>/dev/null || echo 0)
    if [ $((now - last)) -ge "$REBOOT_GAP_S" ]; then
        log "still unreachable after $fails checks, rebooting"
        echo "$now" > "$STATE/last-reboot"
        echo 0 > "$STATE/fails"
        sync
        systemctl reboot
    fi
fi
