#!/bin/sh
set -eu

run=/run/msd-network
control=$run/guard/control
init=/etc/init.d/S45msd-network
device=usb0

ready() {
    test -S "$control" && test -s "$run/wifi.pid" && test -s "$run/dhcp.pid" &&
        ip -4 addr show dev "$device" | grep -q 'inet 10\.0\.2\.' &&
        ip -6 addr show dev "$device" | grep -q 'inet6 fec0::'
}

wait_ready() {
    for _ in $(seq 1 60); do
        if ready; then return 0; fi
        sleep 1
    done
    return 1
}

snapshot() {
    printf 'PIDFD_SAMPLE %s %s %s ' "$1" "$2" "$(cut -d ' ' -f1 /proc/uptime)"
    awk '/^voluntary_ctxt_switches:/ {printf "%s ", $2; found=1} END {exit !found}' "/proc/$monitor/status"
    for device_name in mmcblk0 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
        awk '{printf "%s ", $7}' "/sys/class/block/$device_name/stat"
    done
    printf '\n'
}

observe() {
    modprobe cdc_ether
    wait_ready
    monitor=$(cat "$run/monitor.pid")
    sleep 3
    for trial in 1 2 3 4 5; do
        snapshot "$trial" begin
        sleep 10
        snapshot "$trial" end
    done
    test "$(cat "$run/monitor.pid")" = "$monitor"
    ready
    snapshot 6 begin
    file=$(mktemp /data/.pidfd-test.XXXXXX)
    dd if=/dev/zero of="$file" bs=65536 count=16 status=none
    /usr/sbin/msd-syncfs /data
    snapshot 6 end
    rm "$file"
    /usr/sbin/msd-syncfs /data
}

stopped() {
    test ! -e "$control" || return 1
    for pid in $pids; do
        test ! -d "/proc/$pid" || return 1
    done
    test -z "$(ip -o addr show dev "$device")" &&
        test -z "$(ip -4 route show table all dev "$device")" &&
        test -z "$(ip -6 route show table all dev "$device")"
}

fault() {
    wait_ready
    monitor=$(cat "$run/monitor.pid")
    children=$(cat "/proc/$monitor/task/$monitor/children")
    wifi=$(cat "$run/wifi.pid")
    dhcp=$(cat "$run/dhcp.pid")
    # shellcheck disable=SC2086
    set -- "$1" $children
    test "$#" -eq 3
    pids="$monitor $children $wifi $dhcp"
    start=$(cut -d ' ' -f1 /proc/uptime)
    case "$1" in
        child) kill -KILL "$wifi" ;;
        loss) touch /run/pidfd-qemu-arm-loss; nft add table inet pidfd_probe ;;
        rules) nft delete table inet msd_firewall ;;
        *) return 1 ;;
    esac
    for _ in $(seq 1 100); do
        if stopped; then
            if test "$1" = loss; then test -f /run/pidfd-qemu-injected-loss; fi
            printf 'PIDFD_FAULT %s %s %s PASS\n' "$1" "$start" "$(cut -d ' ' -f1 /proc/uptime)"
            return 0
        fi
        sleep 0.1
    done
    printf 'PIDFD_FAULT %s %s %s FAIL\n' "$1" "$start" "$(cut -d ' ' -f1 /proc/uptime)"
    ip -o addr show dev "$device"
    ip -4 route show table all dev "$device"
    ip -6 route show table all dev "$device"
    ps
    return 1
}

observe
fault child
"$init" start
ip link set dev "$device" up
fault loss
nft delete table inet pidfd_probe
"$init" start
ip link set dev "$device" up
fault rules
