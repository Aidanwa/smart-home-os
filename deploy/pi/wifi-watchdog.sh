#!/bin/sh
# Wi-Fi watchdog. The Pi is on Wi-Fi only; when the router drops it, NetworkManager can fail
# to reconnect and the Pi stays off the network (routines keep running locally, the site
# and Tailscale don't).
#
# NetworkManager gives up for good when the router keeps refusing it: a few rejected
# associations make it think the password is wrong ("no-secrets"), and it never retries on
# its own, even with unlimited autoconnect retries. So this script does the retrying.
#
# Every minute: ping the default gateway. From the 2nd straight failure, if wlan0 isn't
# connected, ask NetworkManager to bring the Wi-Fi connection up again (every check); at FAIL_RESTART restart NetworkManager;
# from FAIL_REBOOT reboot (at most once per REBOOT_GAP_S). A reboot is the last resort: it stops
# Zigbee and the routines, which otherwise keep running without Wi-Fi.
# Logs only on changes. Run from root's crontab; logs to /var/log/wifi-watchdog.log.
set -u
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG=/var/log/wifi-watchdog.log
STATE=/var/lib/wifi-watchdog
CON=${WIFI_CONNECTION:-preconfigured}
FAIL_RESTART=5
FAIL_REBOOT=60
REBOOT_GAP_S=43200

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }

mkdir -p "$STATE"
# One run at a time (a reconnect attempt can outlast the minute).
exec 9> "$STATE/lock"
flock -n 9 || exit 0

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
        exit 0
    fi
fi

wifi_state=$(nmcli -g GENERAL.STATE device show wlan0 2>/dev/null)
if [ "$fails" -ge 2 ] && [ "$fails" -ne "$FAIL_RESTART" ] && [ "${wifi_state%% *}" != 100 ]; then
    # Not associated (100 = connected); a connected Wi-Fi with an unreachable router is left
    # to the restart/reboot steps.
    if nmcli --wait 40 connection up "$CON" >/dev/null 2>&1; then
        log "reconnected $CON (check $fails)"
    elif [ "$fails" -eq 2 ] || [ $((fails % 10)) -eq 0 ]; then
        log "couldn't bring $CON up (check $fails), will keep trying"
    fi
fi
