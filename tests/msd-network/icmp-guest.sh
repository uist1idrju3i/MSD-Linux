#!/bin/sh
ap_namespace=$(awk '/^HWSIM_AP_NETNS / {sub(/pid=/,"",$2); print $2; exit}' /run/hwsim/ap-wpa2.log)
/run/hwsim/icmp server-ns "$ap_namespace" > /run/hwsim/icmp.log 2>&1 &
icmp_pid=$!
tries=0
while ! grep -q '^ICMP_FIXTURE_READY=1$' /run/hwsim/icmp.log; do
    kill -0 "$icmp_pid"
    test "$tries" -lt 10
    sleep 1
    tries=$((tries+1))
done
/etc/init.d/S45msd-network stop
nft -f - <<'ICMP_RULES'
insert rule inet msd_firewall input ip protocol icmp icmp type destination-unreachable icmp code 4 ct state related counter comment "icmp-related"
insert rule inet msd_firewall input ip protocol icmp icmp type destination-unreachable icmp code 4 ct state != related counter comment "icmp-expired"
insert rule inet msd_firewall input ip protocol icmp icmp type echo-request counter comment "icmp-echo4"
insert rule inet msd_firewall input ip protocol icmp icmp type redirect counter comment "icmp-redirect4"
insert rule inet msd_firewall input meta l4proto ipv6-icmp icmpv6 type echo-request counter comment "icmp-echo6"
insert rule inet msd_firewall input meta l4proto ipv6-icmp icmpv6 type nd-redirect counter comment "icmp-redirect6"
ICMP_RULES
/etc/init.d/S45msd-network start
/run/hwsim/helper manage wpa2
printf 'ICMP_COUNTERS_READY=1\n'
/usr/libexec/msd/msd-firewall-monitor check
printf 'ICMP_MONITOR_CHECK=PASS\n'
/run/hwsim/icmp client
/run/hwsim/icmp client6
udp_timeout=$(cat /proc/sys/net/netfilter/nf_conntrack_udp_timeout)
printf '1\n' > /proc/sys/net/netfilter/nf_conntrack_udp_timeout
/run/hwsim/icmp client-expired
printf '%s\n' "$udp_timeout" > /proc/sys/net/netfilter/nf_conntrack_udp_timeout
nft list chain inet msd_firewall input | tee /run/hwsim/icmp-counters.log
awk '/comment "icmp-(related|expired|echo4|redirect4|echo6|redirect6)"/ && /counter packets [1-9][0-9]* / {n++}
     END {exit n != 6}' /run/hwsim/icmp-counters.log
for signature in 'ICMP_FIXTURE_SENT type=3 code=4' 'ICMP_FIXTURE_SENT type=8 code=0' 'ICMP_FIXTURE_SENT type=5 code=1' \
                 'ICMP6_FIXTURE_SENT type=2 code=0' 'ICMP6_FIXTURE_SENT type=128 code=0' 'ICMP6_FIXTURE_SENT type=137 code=0'; do
    grep -q "$signature" /run/hwsim/icmp.log
done
/usr/libexec/msd/msd-firewall check
/usr/libexec/msd/msd-firewall-monitor check
kill "$icmp_pid"
wait "$icmp_pid" || true
icmp_pid=
printf 'ICMP_FW_ACCEPTANCE=PASS\n'
