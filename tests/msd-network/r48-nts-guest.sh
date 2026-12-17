#!/bin/sh
set -eu
sample() {
    printf 'R48_SAMPLE phase=%s uptime=' "$1"
    awk '{print $1}' /proc/uptime
    code=0
    /run/hwsim/nts-detail --trace > /run/hwsim/r48-status || code=$?
    cat /run/hwsim/r48-status
    printf 'R48_QUERY status=%s\n' "$code"
    for file in /sys/class/block/mmcblk0*/stat; do
        printf 'R48_BLOCK device=%s sectors=' "${file%/stat}"
        awk '{print $7}' "$file"
    done
}
observe() {
    phase=$1
    limit=$2
    started=$(awk '{print int($1)}' /proc/uptime)
    i=0
    while :; do
        sample "$phase"
        if test "$((i%5))" = 0; then
            /run/hwsim/clock-sample "$3" || echo R48_CLOCK_ERROR=1
        fi
        good=$(sed -n 's/.*nts_client_recv_good=\([0-9]*\).*/\1/p' /run/hwsim/r48-status)
        if test "$code" = 0 && grep -q 'STA_UNSYNC=0' /run/hwsim/r48-status &&
           test "${good:-0}" -gt "$4"; then
            if test "$phase" = initial ||
               test "$(grep -c 'dstadr=10.77.' /run/hwsim/r48-status)" -ge 3; then
                printf 'R48_RECOVERED phase=%s uptime=' "$phase"
                awk '{print $1}' /proc/uptime
                return 0
            fi
        fi
        current=$(awk '{print int($1)}' /proc/uptime)
        if test "$((current-started))" -ge "$limit"; then
            echo "R48_TIMEOUT phase=$phase"
            return 1
        fi
        i=$((i+1))
        sleep 2
    done
}
case "$1" in
initial) observe initial 900 "$2" 0 ;;
cut)
    sample before-cut
    previous=$(sed -n 's/.*nts_client_recv_good=\([0-9]*\).*/\1/p' /run/hwsim/r48-status)
    printf 'R48_DISCONNECT_BEGIN uptime='
    awk '{print $1}' /proc/uptime
    /bin/sh /run/hwsim/r48-unplug usb-off
    printf 'R48_DISCONNECT_END uptime='
    awk '{print $1}' /proc/uptime
    ip -4 route
    observe wifi 600 "$2" "${previous:-0}"
    sample after-recovery
    cat /run/msd-time/ntp/ntpd.log
    /usr/libexec/msd/msd-firewall check
    ;;
*) exit 2 ;;
esac
