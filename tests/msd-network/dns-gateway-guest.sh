#!/bin/sh
set -eu
state() {
    printf 'T72_STATE uptime=%s pid=%s ' "$(cut -d ' ' -f1 /proc/uptime)" "$(pidof unbound || echo 0)"
    if test -f /run/msd-dns/status; then
        tr '\n' ' ' < /run/msd-dns/status
    else
        printf 'profile=missing available=-1 '
    fi
    awk '$2 ~ /:0035$/ {n++} END {printf "udp53=%d ", n+0}' /proc/net/udp /proc/net/udp6
    awk '{printf "sectors=%s\n", $7}' /sys/class/block/mmcblk0/stat
}
case "$1" in
    event)
        case "$2" in gateway_restored|usb_off_begin|usb_off_end) ;; *) exit 2 ;; esac
        printf 'T72_EVENT phase=%s uptime=%s\n' "$2" "$(cut -d ' ' -f1 /proc/uptime)"
        state
        ;;
    watch)
        test ! -e /run/hwsim/t72-watch.pid
        (
            i=0
            while test "$i" -lt 600; do
                state
                i=$((i+1))
                sleep 1
            done
        ) </dev/null >/run/hwsim/t72-state.log 2>&1 &
        echo "$!" > /run/hwsim/t72-watch.pid
        ;;
    ready)
        i=0
        until grep -q '^available=1$' /run/msd-dns/status 2>/dev/null; do
            i=$((i+1))
            test "$i" -le 180
            sleep 1
        done
        state
        ;;
    query)
        printf 'T72_EVENT phase=%s\n' "$2"
        state
        start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        status=0
        /run/hwsim/dns-query 127.0.0.1 cloudflare.com >/run/hwsim/t72-answer || status=$?
        cat /run/hwsim/t72-answer
        grep -q 'rcode=0 ad=1 answers=' /run/hwsim/t72-answer || status=1
        finish=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        printf 'T72_QUERY phase=%s elapsed_ms=%s status=%s\n' "$2" "$((finish-start))" "$status"
        if test "$2" = both || test "$2" = recovered; then test "$status" -eq 0; fi
        ;;
    collect)
        if test -f /run/hwsim/t72-watch.pid; then
            kill "$(cat /run/hwsim/t72-watch.pid)" 2>/dev/null || true
            cat /run/hwsim/t72-state.log
        fi
        state
        cat /run/msd-dns/launcher.log
        ;;
    *) exit 2 ;;
esac
