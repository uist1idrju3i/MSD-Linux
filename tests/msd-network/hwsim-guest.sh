#!/bin/sh
set -eu
umask 077
printf 'HWSIM_START=1\n'
mkdir /run/hwsim /run/hwsim-input /run/hwsim-control
chmod 0711 /run/hwsim-control
mount -t tmpfs -o mode=0700,size=32m,exec tmpfs /run/hwsim
modprobe usb_storage
i=0
while ! test -b /dev/sda; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
mount -t vfat -o ro /dev/sda /run/hwsim-input
cp /run/hwsim-input/hostapd /run/hwsim-input/helper /run/hwsim-input/busybox /run/hwsim/
chmod 700 /run/hwsim/hostapd /run/hwsim/helper /run/hwsim/busybox
umount /run/hwsim-input
# CHECK_INPUTS
/run/hwsim/hostapd -v > /run/hwsim/version.log 2>&1 || test "$?" -eq 1
grep -qx 'hostapd v2.12' /run/hwsim/version.log
cat /run/hwsim/version.log
/run/hwsim/busybox 2>&1 | head -n 1
uname -a
printf 'TCP_MTU_PROBING='; cat /proc/sys/net/ipv4/tcp_mtu_probing
/etc/init.d/S45msd-network stop
/usr/sbin/msd-syncfs /data
block_writes() {
    for file in /sys/class/block/mmcblk0*/stat; do
        printf '%s ' "$file"
        awk '{print $7}' "$file"
    done
}
printf 'Calibrating test write counter / 試験用の書込み計を校正しています\n'
calibration_before=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
calibration=$(mktemp /data/.hwsim-calibration.XXXXXX)
dd if=/dev/zero of="$calibration" bs=4096 count=1
/usr/sbin/msd-syncfs /data
rm -f "$calibration"
/usr/sbin/msd-syncfs /data
calibration_after=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
test "$calibration_after" -gt "$calibration_before"
printf 'HWSIM_WRITE_CALIBRATION=PASS\n'
block_writes > /run/hwsim/block-before
sleep 5
block_writes > /run/hwsim/block-idle
cmp /run/hwsim/block-before /run/hwsim/block-idle
printf 'HWSIM_IDLE_WRITES=0\n'
modprobe mac80211_hwsim radios=2
test -d /sys/class/net/wlan0
test -d /sys/class/net/wlan1
printf 'HWSIM_RADIOS=2\n'
ap_pid=
cleanup() {
    status=$?
    trap - EXIT
    /etc/init.d/S45msd-network stop || true
    if test -n "$ap_pid"; then kill "$ap_pid" 2>/dev/null || true; wait "$ap_pid" || true; fi
    for log in /run/hwsim/*.log /run/msd-network/wifi.log /run/msd-network/dhcpcd.log; do
        test ! -f "$log" || { printf '\nLOG=%s\n' "$log"; cat "$log"; }
    done
    dmesg | tail -n 80
    printf 'HWSIM_GUEST_EXIT=%s\n' "$status"
    exit "$status"
}
trap cleanup EXIT
# CHECK_SIGNED_REGDB
network_running() {
    start-stop-daemon -K -t -q -x /usr/sbin/wpa_supplicant -u msd-wifi ||
        start-stop-daemon -K -t -q -x /sbin/dhcpcd
}
monitor_faults() {
    for fault in flush monitor-kill; do
        network_running
        /usr/sbin/msd-wifi status | grep '^Ready /'
        if test "$fault" = flush; then
            nft flush ruleset
        else
            kill -KILL "$(cat /run/msd-network/monitor.pid)"
        fi
        tries=0
        while network_running; do
            test "$tries" -lt 5
            sleep 1
            tries=$((tries+1))
        done
        printf 'FIREWALL_MONITOR case=%s status=PASS wait_seconds=%s\n' "$fault" "$tries"
        /etc/init.d/S45msd-network stop
        /etc/init.d/S35nftables start
        /etc/init.d/S45msd-network start
        tries=0
        while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
            test "$tries" -lt 30
            sleep 1
            tries=$((tries+1))
        done
        /run/hwsim/helper manage wpa2
    done
}
for mode in wpa2 sae wrong missing nonpmf noaddr; do
    mkdir -p /run/hwsim/ap
    /run/hwsim/helper config "$mode"
    dhcp=dhcp
    test "$mode" != noaddr || dhcp=nodhcp
    /run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf "$dhcp" > "/run/hwsim/ap-$mode.log" 2>&1 &
    ap_pid=$!
    i=0
    while ! grep -q 'AP-ENABLED' "/run/hwsim/ap-$mode.log"; do
        test "$i" -lt 30
        kill -0 "$ap_pid"
        sleep 1
        i=$((i+1))
    done
    test ! -e /sys/class/net/wlan1
    printf 'HWSIM_AP_ISOLATED case=%s\n' "$mode"
    /run/hwsim/busybox ip addr flush dev wlan0
    rm -f /run/msd-network/dhcpcd/db/*
    if ! /etc/init.d/S45msd-network start; then
        for setting in /proc/sys/net/ipv6/conf/*/use_tempaddr; do
            printf 'NETWORK_PRIVACY_SYSCTL file=%s value=' "$setting"
            cat "$setting"
        done
        /bin/sh -x /etc/init.d/S45msd-network start || true
        exit 1
    fi
    i=0
    while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
        test "$i" -lt 30
        sleep 1
        i=$((i+1))
    done
    pid=$(cat /run/msd-network/wifi.pid)
    awk '/^(Name|Uid|Gid|CapEff|CapBnd|NoNewPrivs|Seccomp):/' "/proc/$pid/status"
    awk '/^Uid:|^Gid:/ {if($2!=202 || $3!=202 || $4!=202 || $5!=202) exit 1; n++}
         /^CapEff:/ {if($2!="0000000000003000") exit 1; n++}
         /^Seccomp:/ {if($2!=2) exit 1; n++}
         END {if(n!=4) exit 1}' "/proc/$pid/status"
    printf 'HWSIM_PRODUCT_IDENTITY case=%s\n' "$mode"
    result=0
    /run/hwsim/helper manage "$mode" || result=$?
    /run/hwsim/busybox ip addr show dev wlan0
    test "$result" -eq 0
    /usr/sbin/msd-wifi status
    if test "$mode" = wpa2 || test "$mode" = sae; then
        ip -4 addr show dev wlan0 | grep -E 'inet 10\.77\.0\.[23]/24'
        grep -E 'wlan0: leased 10\.77\.0\.[23]' /run/msd-network/dhcpcd.log
        printf 'HWSIM_PRODUCT_DHCP case=%s\n' "$mode"
    fi
    if test "$mode" = wpa2; then monitor_faults; fi
    if test "$mode" = wpa2; then
        tries=0
        temporary=
        while test -z "$temporary"; do
            temporary=$(ip -6 addr show dev wlan0 | awk '/inet6 2001:db8:77:.*secondary/ && !/tentative|deprecated|dadfailed/ {split($2,a,"/"); print a[1]; exit}')
            test -z "$temporary" || break
            test "$tries" -lt 30
            sleep 1
            tries=$((tries+1))
        done
        ip -6 addr show dev wlan0
        ip -6 route get 2001:db8:77::42 | tee /run/hwsim/privacy-route.log
        grep -F "src $temporary" /run/hwsim/privacy-route.log
        printf 'DHCP_LIMITS_PRIVACY=PASS\n'
        ip -4 route show dev wlan0 | tee /run/hwsim/routes.log
        /run/hwsim/helper route-mtu
        /sbin/dhcpcd --config /etc/msd-network/dhcpcd.conf -4 -U wlan0 > /run/hwsim/lease.log
        cat /run/hwsim/lease.log
        if grep -E 'domain_name|domain_search|host_name|ntp_servers|unknown|192.0.2.53|poison' /run/hwsim/lease.log; then exit 1; fi
        printf 'nameserver 127.0.0.1\nnameserver ::1\n' > /run/hwsim/resolv.expected
        cmp /run/hwsim/resolv.expected /run/resolv.conf
        test "$(hostname)" != poison-host
        printf 'DHCP_LIMITS_UNUSED_OPTIONS=PASS\n'
        # TCP_BH_CHECKS
        # ICMP_CHECKS
    fi
    /run/hwsim/helper audit
    /usr/sbin/msd-wifi forget
    /usr/sbin/msd-wifi status | grep 'RAM profile: absent'
    /run/hwsim/helper forgotten
    # GUARD_EXIT_CHECKS
    /etc/init.d/S45msd-network stop
    kill "$ap_pid"
    wait "$ap_pid" || true
    ap_pid=
    i=0
    while ! test -d /sys/class/net/wlan1; do
        test "$i" -lt 30
        sleep 1
        i=$((i+1))
    done
done
block_writes > /run/hwsim/block-after
cat /run/hwsim/block-before /run/hwsim/block-after
cmp /run/hwsim/block-before /run/hwsim/block-after
printf 'HWSIM_PRODUCT_WRITES=0\n'
printf 'HWSIM_ALL_PASS=1\n'
