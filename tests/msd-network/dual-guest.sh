#!/bin/sh
set -eu
wait_address() {
    i=0
    while ! ip -4 addr show "$1" | grep -q 'inet '; do
        i=$((i+1)); test "$i" -lt 90; sleep 1
    done
}
snapshot() {
    printf 'DUAL_SNAPSHOT phase=%s uptime=' "$1"; cut -d ' ' -f1 /proc/uptime
    ip -4 addr; ip -6 addr; ip -4 route; ip -6 route
    cat /run/resolv.conf
    msd-wifi status
    /usr/libexec/msd/msd-firewall check
    /run/hwsim/ps-read || true
    now=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
    baseline=$(cat /run/hwsim/write-baseline)
    printf 'DUAL_WRITE phase=%s sectors=%s delta=%s\n' "$1" "$now" "$((now-baseline))"
}
probe() {
    for destination in "$(cat /run/hwsim/endpoint)" 2001:db8:88::2; do
        result=0
        /run/hwsim/helper probe "$destination" || result=$?
        printf 'DUAL_PROBE destination=%s status=%s\n' "$destination" "$result"
    done
}
reach() {
    started=${4:-$(awk '{printf "%.0f", $1*1000}' /proc/uptime)}
    while :; do
        /run/hwsim/helper probe "$(cat /run/hwsim/endpoint)" > /run/hwsim/probe4 || true
        /run/hwsim/helper probe 2001:db8:88::2 > /run/hwsim/probe6 || true
        now=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        if grep -q "path=$2" /run/hwsim/probe4 && grep -q "path=${3:-$2}" /run/hwsim/probe6; then
            cat /run/hwsim/probe4 /run/hwsim/probe6
            printf 'DUAL_SWITCH phase=%s path=%s elapsed_ms=%s status=pass\n' "$1" "$2" "$((now-started))"
            break
        fi
        if test "$((now-started))" -gt 90000; then
            cat /run/hwsim/probe4 /run/hwsim/probe6
            printf 'DUAL_SWITCH phase=%s path=%s elapsed_ms=%s status=timeout\n' "$1" "$2" "$((now-started))"
            return 1
        fi
        sleep 1
    done
}
case "$1" in
    setup)
        modprobe cdc_ether
        ip link set usb0 name uplink0
        if test -f /run/hwsim/msd-monitor; then
            mount --bind /run/hwsim/msd-monitor /usr/libexec/msd/msd-firewall-monitor
            mount --bind /run/hwsim/msd-wifi /usr/sbin/msd-wifi
        fi
        sha256sum /usr/libexec/msd/msd-firewall-monitor /usr/sbin/msd-wifi /usr/sbin/wpa_supplicant
        /run/hwsim/helper config "$2"
        touch /run/hwsim/limits
        /run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf dhcp > /run/hwsim/ap.log 2>&1 &
        echo "$!" > /run/hwsim/ap.pid
        sleep 8
        /etc/init.d/S45msd-network start
        sleep 3
        /run/hwsim/helper manage "$2"
        sleep 8
        awk '{print $7}' /sys/class/block/mmcblk0/stat > /run/hwsim/write-baseline
        snapshot setup
        ;;
    up)
        wait_address usb0
        sleep 8
        snapshot up
        probe
        ;;
    probe) snapshot "$2"; probe ;;
    link-off) ip link set usb0 down; reach link-off wifi; snapshot link-off ;;
    link-on) ip link set usb0 up; reach link-on wired; snapshot link-on ;;
    address-off)
        switch_start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        ip -4 addr flush dev usb0
        reach address-off wifi wired "$switch_start"
        snapshot address-off; probe
        ;;
    address-on)
        switch_start=$(awk '{printf "%.0f", $1*1000}' /proc/uptime)
        ip link set usb0 down
        ip link set usb0 up
        reach address-on wired wired "$switch_start"; snapshot address-on; probe
        ;;
    gateway-off)
        ip -6 route del 2001:db8:88::/64 dev usb0 || true
        snapshot gateway-off; probe
        sleep 35
        snapshot gateway-later; probe
        ;;
    gateway-on)
        sleep 3
        snapshot gateway-on; probe
        ;;
    ipv6-default)
        ip -6 route del 2001:db8:88::/64 dev usb0
        ip -6 route get 2001:db8:88::2
        /run/hwsim/helper probe 2001:db8:88::2
        ip -6 route get 2001:db8:88::2
        ;;
    disconnect|forget)
        msd-wifi "$1"
        sleep 8
        snapshot "$1"
        msd-wifi status | grep '^Offline /'
        ;;
    offline)
        sleep 8
        msd-wifi status | grep '^Offline /'
        snapshot suppressed
        ;;
    connect) /run/hwsim/helper manage "$2"; sleep 5; snapshot reconnect ;;
    save)
        before=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
        /run/hwsim/store-interact save y
        after=$(awk '{print $7}' /sys/class/block/mmcblk0/stat)
        printf 'DUAL_SAVE progress_sectors=%s\n' "$((after-before))"
        echo "$after" > /run/hwsim/write-baseline
        sleep 40
        snapshot saved-idle
        ;;
    restore)
        /etc/init.d/S45msd-network stop
        /etc/init.d/S45msd-network start
        reach saved-restore wired
        i=0
        while ! msd-wifi status | grep -q '^Ready /'; do
            i=$((i+1)); test "$i" -lt 90; sleep 1
        done
        snapshot restored
        ;;
    wrong) /run/hwsim/helper manage wrong ;;
    lease-short)
        msd-wifi disconnect
        kill "$(cat /run/hwsim/udhcpd.pid)"
        sed -i 's/option lease 600/option lease 20/' /run/hwsim/udhcpd.conf
        echo 'min_lease 10' >> /run/hwsim/udhcpd.conf
        /run/hwsim/helper namespace "$(cat /run/hwsim/ap-netns.pid)" /run/hwsim/busybox udhcpd -f /run/hwsim/udhcpd.conf > /run/hwsim/short-lease.log 2>&1 &
        sleep 2
        /run/hwsim/helper manage "$2"
        snapshot short-lease
        kill "$(cat /run/hwsim/udhcpd.pid)"
        sleep 35
        snapshot expired-lease
        probe
        ;;
    lease-normal)
        sed -i 's/option lease 20/option lease 600/' /run/hwsim/udhcpd.conf
        /run/hwsim/helper namespace "$(cat /run/hwsim/ap-netns.pid)" /run/hwsim/busybox udhcpd -f /run/hwsim/udhcpd.conf > /run/hwsim/normal-lease.log 2>&1 &
        sleep 2
        ;;
    flush|kill)
        if test "$1" = flush; then nft flush ruleset
        else kill -KILL "$(cat /run/msd-network/monitor.pid)"; fi
        sleep 8
        if pidof wpa_supplicant || pidof dhcpcd; then exit 1; fi
        for destination in "$(cat /run/hwsim/endpoint)" 2001:db8:88::2; do
            if /run/hwsim/helper probe "$destination"; then exit 1; fi
        done
        ip -4 addr; ip -6 addr; ip -4 route; ip -6 route
        echo "DUAL_GATE fault=$1 status=closed"
        ;;
    firewall-on) /etc/init.d/S35nftables start ;;
    audit) /run/hwsim/helper audit ;;
    restart) /etc/init.d/S45msd-network stop; /etc/init.d/S45msd-network start; sleep 4 ;;
    diagnostics)
        ip -4 addr; ip -6 addr; ip -4 route; ip -6 route
        for log in /run/msd-network/*.log /run/msd-dns/*.log /run/msd-time/ntp/*.log /run/hwsim/ap.log; do
            test ! -f "$log" || cat "$log"
        done
        printf 'DUAL_FINAL_SECTORS='; awk '{print $7}' /sys/class/block/mmcblk0/stat
        ;;
    *) exit 1 ;;
esac
