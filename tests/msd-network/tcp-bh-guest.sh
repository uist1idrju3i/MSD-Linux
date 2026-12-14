#!/bin/sh
ap_namespace=$(sed -n 's/^HWSIM_AP_NETNS pid=\([0-9][0-9]*\) phy=.*/\1/p' /run/hwsim/ap-wpa2.log)
test -n "$ap_namespace"
cat > /run/hwsim/tcp-bh.nft <<'TCP_BH_RULES'
table inet tcp_bh {
    chain input {
        type filter hook input priority 0; policy accept;
        tcp dport 40078 ip length > 800 counter reject with icmp type 4
    }
    chain output {
        type filter hook output priority 0; policy accept;
        ip protocol icmp icmp type destination-unreachable icmp code 4 counter drop comment "tcp-bh-icmp"
    }
}
TCP_BH_RULES
/run/hwsim/tcp-bh rules-ns "$ap_namespace"
/run/hwsim/tcp-bh server-ns "$ap_namespace" > /run/hwsim/tcp-bh.log 2>&1 &
tcp_server=$!
tries=0
while ! grep -q TCP_BH_SERVER_READY=1 /run/hwsim/tcp-bh.log; do
    kill -0 "$tcp_server"
    test "$tries" -lt 10
    sleep 1
    tries=$((tries+1))
done
for mode in 0 1; do
    printf '%s\n' "$mode" > /proc/sys/net/ipv4/tcp_mtu_probing
    test "$(cat /proc/sys/net/ipv4/tcp_mtu_probing)" = "$mode"
    if ! /run/hwsim/tcp-bh "client-$mode" > "/run/hwsim/tcp-bh-$mode.log" 2>&1; then
        cat "/run/hwsim/tcp-bh-$mode.log"
        exit 1
    fi
    cat "/run/hwsim/tcp-bh-$mode.log"
done
/run/hwsim/tcp-bh counters-ns "$ap_namespace" | tee /run/hwsim/tcp-bh-counters.log
grep -E 'counter packets [1-9][0-9]* .*"tcp-bh-icmp"' /run/hwsim/tcp-bh-counters.log
kill "$tcp_server"
wait "$tcp_server" || true
printf 'TCP_BH_ACCEPTANCE=PASS\n'
