#!/bin/sh
set -eu
mkdir -p /run/t59-first
snapshot() {
    read -r uptime rest < /proc/uptime
    read -r _ _ _ _ _ _ p7 rest < /sys/class/block/mmcblk0p7/stat
    dm=absent
    if [ -f /sys/class/block/dm-0/stat ]; then
        read -r _ _ _ _ _ _ dm rest < /sys/class/block/dm-0/stat
    fi
    generation=absent
    commits=absent
    for file in /sys/fs/btrfs/*/generation; do
        [ -f "$file" ] || continue
        read -r generation < "$file"
        while read -r key value; do
            [ "$key" != commits ] || commits=$value
        done < "${file%generation}commit_stats"
    done
    line="T59F_POINT phase=$1 uptime=$uptime p7=$p7 dm0=$dm generation=$generation commits=$commits"
    printf '%s\n' "$line" >> /run/t59-first/samples
}
case "$1" in
    point)
        snapshot "$2"
        printf '%s\n' "$line" > /dev/ttyAMA1
        ;;
    run)
        while :; do
            snapshot tick
            sleep 1
        done
        ;;
    *) exit 1 ;;
esac
