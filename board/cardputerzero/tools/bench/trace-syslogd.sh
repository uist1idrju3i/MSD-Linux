#!/bin/sh
set -eu
umask 077
d=/run/trace-syslogd
mkdir "$d"
mount -t tmpfs -o mode=0700,size=16m,exec tmpfs "$d"
mkdir "$d/input"
modprobe usb_storage
n=0
while ! test -b /dev/sda; do
    test "$n" -lt 30
    n=$((n+1))
    sleep 1
done
mount -t vfat -o ro /dev/sda "$d/input"
cp "$d/input/strace" "$d/strace"
umount "$d/input"
chmod 700 "$d/strace"
printf '%s  %s\n' "$1" "$d/strace" | sha256sum -c -
pid=$(cat /run/syslogd.pid)
test "$(cat "/proc/$pid/comm")" = syslogd
test "$(readlink -f /var/log)" = /tmp
awk '$2 == "/tmp" && $3 == "tmpfs" { found = 1 } END { exit !found }' /proc/mounts
file=/var/log/messages
test -s "$file"
printf 'SYSLOG_BEFORE phase=%s lines=%s\n' "$2" "$(wc -l < "$file")"
printf 'SYSLOG_BEFORE_AUTH phase=%s records=%s\n' "$2" "$(grep -cE 'login\[|su\[|sudo\[' "$file" || true)"
"$d/strace" -qq -s 0 -o "$d/trace" -p "$pid" >"$d/error" 2>&1 &
tracer=$!
trap 'kill "$tracer" 2>/dev/null || true; cat "$d/error"' EXIT
n=0
while ! grep -Eq "^TracerPid:[[:space:]]+$tracer$" "/proc/$pid/status"; do
    kill -0 "$tracer"
    test "$n" -lt 15
    n=$((n+1))
    sleep 1
done
wait_log() {
    n=0
    while ! grep -q "$1" "$file"; do
        test "$n" -lt 15
        n=$((n+1))
        sleep 1
    done
}
logger -t msd-trace "MSD_SYSLOG_RECOVERY_PHASE_$2"
wait_log "MSD_SYSLOG_RECOVERY_PHASE_$2"
printf 'SYSLOG_LOGGED phase=%s\n' "$2"
kill -HUP "$pid"
logger -t msd-trace MSD_SYSLOG_AFTER_HUP
wait_log MSD_SYSLOG_AFTER_HUP
test "$(cat /run/syslogd.pid)" = "$pid"
printf 'SYSLOG_HUP_SURVIVED=1\n'
dd if=/dev/zero of="$file" bs=1024 count=256 2>/dev/null
sleep 2
logger -t msd-trace MSD_SYSLOG_ROTATED
wait_log MSD_SYSLOG_ROTATED
test -s "$file.0"
printf 'SYSLOG_ROTATED_BYTES=%s\n' "$(wc -c < "$file.0")"
/etc/init.d/S01syslogd stop
wait "$tracer"
trap - EXIT
test ! -d "/proc/$pid"
grep -q 'syslogd exiting' "$file"
printf 'SYSLOG_STOPPED=1\nSYSLOG_TRACE_BEGIN\n'
cat "$d/trace"
printf 'SYSLOG_TRACE_END\nSYSLOG_TRACE_DONE=1\n'
