#!/bin/sh
set -eu
printf 'T73_SNAPSHOT phase=%s uptime=%s\n' "$1" "$(cut -d ' ' -f1 /proc/uptime)"
for file in /sys/class/block/mmcblk0*/stat /sys/class/block/dm-*/stat; do
    test -f "$file" || continue
    printf 'T73_BLOCK device=%s sectors=%s\n' "$(basename "$(dirname "$file")")" "$(awk '{print $7}' "$file")"
done
for file in /sys/fs/btrfs/*/commit_stats; do
    test -f "$file" || continue
    printf 'T73_BTRFS commits=%s\n' "$(sed -n 's/^commits //p' "$file")"
done
printf 'T73_IMAGE_VERSION='
cat /usr/lib/msd/version
if test -f /data/rauc/min-version; then
    printf 'T73_FLOOR='
    sed -n 's/^version=//p' /data/rauc/min-version
fi
