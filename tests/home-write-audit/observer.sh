#!/bin/sh
set -eu
mkdir -p /run/t59
chown 1000:1000 /run/t59
chmod 700 /run/t59
touch /run/t59/reference
sample() {
    read -r uptime rest < /proc/uptime
    read -r _ _ _ _ _ _ p7 rest < /sys/class/block/mmcblk0p7/stat
    read -r _ _ _ _ _ _ dm rest < /sys/class/block/dm-0/stat
    size=$(stat -c %s /data/home/muromi/.ash_history 2>/dev/null || printf absent)
    printf 'T59_SAMPLE phase=%s uptime=%s p7=%s dm0=%s history=%s\n' "$phase" "$uptime" "$p7" "$dm" "$size" >> /run/t59/samples
}
pause() {
    n=$1
    while [ "$n" -gt 0 ]; do sample; sleep 1; n=$((n-1)); done
}
point() {
    sample
    printf 'T59_POINT phase=%s state=%s uptime=%s p7=%s dm0=%s history=%s\n' "$phase" "$1" "$uptime" "$p7" "$dm" "$size" > /dev/ttyAMA1
}
phase=setup
printf 'T59_OBSERVER_READY\n' > /dev/ttyAMA1
while :; do
    if [ ! -f /run/t59/request ]; then sample; sleep 1; continue; fi
    phase=$(cat /run/t59/request)
    rm /run/t59/request
    case "$phase" in *[!a-zA-Z0-9_-]*|'') exit 2;; esac
    case "$phase" in
        positive)
            dd if=/dev/zero of=/data/home/muromi/.t59-control bs=4096 count=1 2>/dev/null;;
        cleanup) rm /data/home/muromi/.t59-control;;
        idle-*) pause 30;;
        exit-*) pause 40;;
    esac
    point raw
    /usr/sbin/msd-syncfs /data
    find /data -xdev -newer /run/t59/reference -exec stat -c 'T59_CHANGED %n size=%s mtime=%Y' '{}' \; > /dev/ttyAMA1
    touch /run/t59/reference
    point 'done'
done
