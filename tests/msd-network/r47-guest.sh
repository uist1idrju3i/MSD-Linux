#!/bin/sh
set -eu
baseline_config()
{
    sed '/^[[:space:]]*discard-timeout:/d;
         /^[[:space:]]*tcp-auth-query-timeout:/d;
         /^[[:space:]]*infra-cache-max-rtt:/d;
         /^[[:space:]]*outbound-msg-retry:/d' "$1"
}
case "$1" in
setup)
    date -u -s "@$2"
    mkdir -p /run/msd-time
    touch /run/msd-time/time-known
    chmod 644 /run/msd-time/time-known
    /etc/init.d/S47msd-time stop
    baseline_config /etc/unbound/unbound.conf > /run/hwsim/r47-original.conf
    sed 's|/run/msd-dns/forward.conf|/run/r47-forward.conf|' /run/hwsim/r47-original.conf > /run/hwsim/r47-config.conf
    printf '%s\n' 'forward-zone:' '  name: "."' '  forward-first: no' '  forward-tls-upstream: yes' > /run/r47-forward.conf
    for ip in 1.1.1.2 1.0.0.2 2606:4700:4700::1112 2606:4700:4700::1002; do
        printf '  forward-addr: %s@853#security.cloudflare-dns.com\n' "$ip" >> /run/r47-forward.conf
    done
    cp /run/r47-forward.conf /run/hwsim/r47-forward-all.conf
    chmod 644 /run/hwsim/r47-*.conf /run/r47-forward.conf
    mount --bind /run/hwsim/r47-config.conf /etc/unbound/unbound.conf
    /etc/init.d/S48msd-dns restart
    i=0
    while ! pidof unbound >/dev/null || ! grep -q '^available=1$' /run/msd-dns/status; do
        if grep -q 'fatal error' /run/msd-dns/launcher.log; then
            cat /run/msd-dns/launcher.log
            exit 1
        fi
        test "$i" -lt 180
        i=$((i+1))
        sleep 1
    done
    cat /run/msd-dns/status
    sleep 15
    ;;
product)
    phase=$2
    i=0
    while ! grep -q '^available=1$' /run/msd-dns/status; do
        test "$i" -lt 180
        i=$((i+1))
        sleep 1
    done
    before=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
    pid=$(pidof unbound)
    printf '\nR47_READY variant=product phase=%s iteration=1 pid=%s\n' "$phase" "$pid"
    start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    result=0
    /run/hwsim/dns-query 127.0.0.1 "$3" > /run/hwsim/r47-product-answer || result=$?
    finish=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    grep -q 'rcode=0 ad=1 answers=' /run/hwsim/r47-product-answer || result=1
    printf 'R47_FINISHED variant=product phase=%s iteration=1 pid=%s\n' "$phase" "$(pidof unbound)"
    printf 'R47_QUERY variant=product phase=%s iteration=1 elapsed_ms=%s status=%s\n' "$phase" "$((finish-start))" "$result"
    cat /run/hwsim/r47-product-answer
    /run/hwsim/dns-query 127.0.0.1 dnssec-failed.org > /run/hwsim/r47-product-bogus
    cat /run/hwsim/r47-product-bogus
    grep -q 'rcode=2 ad=0 answers=0' /run/hwsim/r47-product-bogus
    after=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
    printf 'R47_WRITE variant=product phase=%s sectors=%s\n' "$phase" "$((after-before))"
    test "$result" -eq 0
    test "$((finish-start))" -le 10000
    test "$pid" = "$(pidof unbound)"
    test "$after" -eq "$before"
    ;;
measure)
    variant=$2
    sed 's|/run/msd-dns/forward.conf|/run/r47-forward.conf|;s/verbosity: 1/verbosity: 4/' /run/hwsim/r47-original.conf > /run/hwsim/r47-next.conf
    cp /run/hwsim/r47-forward-all.conf /run/r47-forward.conf
    case "$variant" in
        baseline) ;;
        retry) printf 'server:\n  tcp-auth-query-timeout: 1000\n  infra-cache-max-rtt: 2000\n  outbound-msg-retry: 2\n' >> /run/hwsim/r47-next.conf ;;
        discard) printf 'server:\n  discard-timeout: 0\n' >> /run/hwsim/r47-next.conf ;;
        combined) printf 'server:\n  discard-timeout: 0\n  tcp-auth-query-timeout: 1000\n  infra-cache-max-rtt: 2000\n  outbound-msg-retry: 2\n' >> /run/hwsim/r47-next.conf ;;
        endpoints) sed '/forward-addr: .*:.*@/d' /run/hwsim/r47-forward-all.conf > /run/r47-forward.conf ;;
        *) exit 2 ;;
    esac
    cat /run/hwsim/r47-next.conf > /run/hwsim/r47-config.conf
    /usr/sbin/unbound-checkconf
    before=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
    for iteration in 1 2 3 4 5; do
        /etc/init.d/S48msd-dns stop
        : > /run/msd-dns/launcher.log
        /etc/init.d/S48msd-dns start
        i=0
        while ! grep -q '^profile=cloudflare-853$' /run/msd-dns/status ||
              ! grep -q '^available=1$' /run/msd-dns/status; do
            test "$i" -lt 180
            i=$((i+1))
            sleep 1
        done
        /run/hwsim/helper dns-log-limit "$(cat /run/msd-dns/launcher.pid)"
        /run/hwsim/helper dns-log-limit "$(pidof unbound)"
        printf 'R47_READY variant=%s phase=%s iteration=%s pid=%s\n' "$variant" "$3" "$iteration" "$(pidof unbound)"
        sleep 2
        start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        result=0
        /run/hwsim/dns-query 127.0.0.1 www.debian.org > /run/hwsim/r47-answer || result=$?
        finish=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        printf 'R47_FINISHED variant=%s phase=%s iteration=%s pid=%s\n' "$variant" "$3" "$iteration" "$(pidof unbound)"
        grep -q 'rcode=0 ad=1 answers=' /run/hwsim/r47-answer || result=1
        printf '\nR47_QUERY variant=%s phase=%s iteration=%s elapsed_ms=%s status=%s\n' "$variant" "$3" "$iteration" "$((finish-start))" "$result"
        cat /run/hwsim/r47-answer
        count=$(grep -c 'drop reply, it is older than discard-timeout' /run/msd-dns/launcher.log || true)
        printf 'R47_DISCARD variant=%s phase=%s iteration=%s replies=%s\n' "$variant" "$3" "$iteration" "$count"
        grep -E 'resolving |query response|tcp error|TCP-time|drop reply|validation|validated|sending to|servselect ip6|processQueryTargets:.*DNSKEY' /run/msd-dns/launcher.log || true
        printf '\n'
    done
    after=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
    printf 'R47_WRITE variant=%s phase=%s sectors=%s\n' "$variant" "$3" "$((after-before))"
    ;;
*) exit 2 ;;
esac
