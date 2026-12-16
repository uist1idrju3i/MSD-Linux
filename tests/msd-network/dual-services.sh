#!/bin/sh
set -eu
case "$1" in
    setup)
        date -u -s "@$2"
        mkdir -p /run/msd-time
        touch /run/msd-time/time-known
        chmod 644 /run/msd-time/time-known
        /etc/init.d/S47msd-time restart
        /etc/init.d/S48msd-dns restart
        ;;
    query)
        printf 'DUAL_SERVICES phase=%s uptime=' "$2"; cut -d ' ' -f1 /proc/uptime
        cat /run/resolv.conf
        query_status=0
        /run/hwsim/dns-query 127.0.0.1 "$3" || query_status=$?
        printf 'DUAL_DNS phase=%s status=%s\n' "$2" "$query_status"
        /run/hwsim/nts-query --trace || true
        for file in /run/msd-dns/status /run/msd-dns/launcher.log /run/msd-time/launcher.log /run/msd-time/ntp/ntpd.log; do
            test ! -f "$file" || { printf 'DUAL_LOG=%s\n' "$file"; tail -n 20 "$file"; }
        done
        ;;
    *) exit 1 ;;
esac
