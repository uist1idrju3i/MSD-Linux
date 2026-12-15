#!/bin/sh
set -eu
steady() {
    i=0
    until grep -q '^available=1$' /run/msd-dns/status 2>/dev/null; do
        i=$((i+1)); test "$i" -lt 120; sleep 1
    done
    sleep 3
}
case "$1" in
debug)
    sed 's/verbosity: 1/verbosity: 4/' /etc/unbound/unbound.conf > /run/hwsim/unbound-debug.conf
    chmod 644 /run/hwsim/unbound-debug.conf
    mount --bind /run/hwsim/unbound-debug.conf /etc/unbound/unbound.conf
    echo 0 > /run/hwsim/dns-log-count
    ;;
snapshot)
    echo 'DUAL_DIAGNOSTIC=snapshot'
    date -u
    cat /run/msd-dns/forward.conf /run/msd-dns/status /run/resolv.conf
    cat /etc/unbound/unbound.conf
    cat /proc/net/tcp /proc/net/tcp6
    for process in /proc/[0-9]*; do
        name=
        read -r name < "$process/comm" 2>/dev/null || continue
        if test "$name" = unbound; then
            echo "DUAL_UNBOUND process=$process"
            cat "$process/status"
            ls -l "$process/fd"
        fi
    done
    nft list ruleset
    /usr/libexec/msd/msd-firewall check
    /run/hwsim/helper namespace "$(cat /run/hwsim/ap-netns.pid)" /bin/sh -c 'ip addr; ip route; ip -6 route; ip neigh; nft list ruleset'
    ;;
tls)
    for namespace in guest ap; do
        for destination in 1.1.1.2:853 1.0.0.2:853 '[2606:4700:4700::1112]:853'; do
            echo "DUAL_TLS namespace=$namespace destination=$destination"
            if test "$namespace" = guest; then
                timeout 12 openssl s_client -connect "$destination" -servername security.cloudflare-dns.com -verify_hostname security.cloudflare-dns.com -verify_return_error -tls1_3 -brief </dev/null || true
            else
                /run/hwsim/helper namespace "$(cat /run/hwsim/ap-netns.pid)" /bin/sh -c "timeout 12 openssl s_client -connect $destination -servername security.cloudflare-dns.com -verify_hostname security.cloudflare-dns.com -verify_return_error -tls1_3 -brief </dev/null" || true
            fi
        done
    done
    ;;
query)
    if test -f /run/hwsim/dns-log-count; then
        index=$(cat /run/hwsim/dns-log-count)
        cp /run/msd-dns/launcher.log "/run/hwsim/dns-debug-$index.log"
        echo "DUAL_DNS_LOG archive=$index"
        cat "/run/hwsim/dns-debug-$index.log"
        : > /run/msd-dns/launcher.log
        echo "$((index+1))" > /run/hwsim/dns-log-count
    fi
    started=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    echo "DUAL_QUERY_BEGIN name=$2 uptime_ms=$started"
    status=0
    /run/hwsim/dns-query 127.0.0.1 "$2" > /run/hwsim/dns-answer || status=$?
    cat /run/hwsim/dns-answer
    grep -q 'rcode=0 ' /run/hwsim/dns-answer || status=1
    finished=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
    printf 'DUAL_RESOLVE name=%s elapsed_ms=%s status=%s\n' "$2" "$((finished-started))" "$status"
    cat /run/msd-dns/launcher.log
    ;;
restart) rm -f /run/msd-dns/status; /etc/init.d/S48msd-dns restart; steady ;;
steady) steady ;;
v4|v6)
    if test "$1" = v4; then old=yes; new=no; else old=no; new=yes; fi
    sed "s/do-ip6: $old/do-ip6: $new/" /etc/unbound/unbound.conf > "/run/hwsim/unbound-$1.conf"
    chmod 644 "/run/hwsim/unbound-$1.conf"
    mount --bind "/run/hwsim/unbound-$1.conf" /etc/unbound/unbound.conf
    rm -f /run/msd-dns/status
    /etc/init.d/S48msd-dns restart
    steady
    ;;
upstream-unreachable)
    /run/hwsim/helper namespace "$(cat /run/hwsim/ap-netns.pid)" /bin/sh -c 'ip -6 route add unreachable 2000::/3; ip -6 route'
    ;;
*) exit 2 ;;
esac
