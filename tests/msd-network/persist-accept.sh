#!/bin/sh
set -eu
block_writes() {
    for file in /sys/class/block/mmcblk0*/stat; do
        printf '%s ' "$file"; awk '{print $7}' "$file"
    done
}
wait_status() {
    count=0
    while :; do
        msd-wifi status > /run/hwsim/status
        if grep -q "$1" /run/hwsim/status; then break; fi
        count=$((count+1)); test "$count" -lt 90; sleep 1
    done
    cat /run/hwsim/status
}
expect_wired_ready() {
    wait_status '^Wired ready /'
    wait_status '^Ready /'
    test -e /run/msd-network/wifi.pid
    grep 'RAM profile: present' /run/hwsim/status
    ip -4 addr show usb0 | grep 'inet 10.0.2.'
    /usr/libexec/msd/msd-firewall check
    printf 'PERSIST_WIRED_READY_POLICY=dual\n'
}
measure() {
    label=$1
    shift
    block_writes > /run/hwsim/before
    "$@"
    block_writes > /run/hwsim/after
    cmp /run/hwsim/before /run/hwsim/after
    printf 'PERSIST_OPERATION_WRITES=%s:0\n' "$label"
}
closed() {
    count=0
    while start-stop-daemon -K -t -q -x /sbin/dhcpcd ||
          start-stop-daemon -K -t -q -x /usr/sbin/wpa_supplicant; do
        count=$((count+1)); test "$count" -lt 15; sleep 1
    done
    printf 'PERSIST_GATE_CLOSED=PASS\n'
}
usb_off() { /run/hwsim/accept-wired.sh usb-off; }
usb_on() { /run/hwsim/accept-wired.sh usb-on; }
case "$1" in
    seed)
        /run/hwsim/helper manage wpa2
        block_writes > /run/hwsim/save-before
        /run/hwsim/store-interact save y
        block_writes > /run/hwsim/save-after
        printf 'PERSIST_SEED_WINDOW_BEGIN\n'
        cat /run/hwsim/save-before /run/hwsim/save-after
        printf 'PERSIST_SEED_WINDOW_END\n'
        sleep 40
        block_writes > /run/hwsim/idle
        cmp /run/hwsim/save-after /run/hwsim/idle
        printf 'PERSIST_SEED_AFTER_WRITES=0\nPERSIST_ACCEPT=PASS\n'
        ;;
    wired|firewall|monitor)
        cmp /run/hwsim/boot-before /run/hwsim/boot-after
        expect_wired_ready
        block_writes > /run/hwsim/whole-before
        if test "$1" = firewall; then
            printf '#!/bin/sh\nprintf "checked\\n" >> /run/hwsim/gate-check\nexit 1\n' > /run/hwsim/bad-firewall
            chmod 700 /run/hwsim/bad-firewall
            mount --bind /run/hwsim/bad-firewall /usr/libexec/msd/msd-firewall
            if msd-wifi retry; then exit 1; fi
            usb_off
            closed
            test -s /run/hwsim/gate-check
        elif test "$1" = monitor; then
            kill -KILL "$(cat /run/msd-network/monitor.pid)"
            usb_off
            closed
        else
            usb_off
            wait_status '^Ready /'
            /usr/libexec/msd/msd-firewall check
            measure disconnect msd-wifi disconnect
            usb_on
            wait_status '^Wired ready /'
            wait_status '^Offline /'
            usb_off
            sleep 15
            wait_status '^Offline /'
            grep 'RAM profile: absent' /run/hwsim/status
            msd-wifi restore
            grep 'RAM profile: absent' /run/hwsim/status
            sleep 8
            wait_status '^Offline /'
            printf 'PERSIST_NO_RECONNECT=PASS\n'
        fi
        sleep 40
        block_writes > /run/hwsim/whole-after
        cat /run/hwsim/whole-before /run/hwsim/whole-after
        cmp /run/hwsim/whole-before /run/hwsim/whole-after
        /run/hwsim/helper audit
        printf 'PERSIST_RUNTIME_WRITES=0\nPERSIST_ACCEPT=PASS\n'
        ;;
    ordinary)
        wait_status '^Ready /'
        cmp /run/hwsim/boot-before /run/hwsim/boot-after
        measure status msd-wifi status
        measure retry msd-wifi retry
        measure disconnect msd-wifi disconnect
        measure connect /run/hwsim/helper manage wpa2
        measure save-refusal /run/hwsim/store-interact save n
        measure delete-refusal /run/hwsim/store-interact forget n
        measure connect-again /run/hwsim/helper manage wpa2
        measure forget msd-wifi forget
        msd-wifi status | grep 'RAM profile: absent'
        block_writes > /run/hwsim/idle-before
        sleep 40
        block_writes > /run/hwsim/idle-after
        cmp /run/hwsim/idle-before /run/hwsim/idle-after
        /run/hwsim/helper audit
        printf 'PERSIST_IDLE_WRITES=0\nPERSIST_ACCEPT=PASS\n'
        ;;
    cut)
        /run/hwsim/helper manage wrong
        printf '%s' "$2" > /run/hwsim/cut
        block_writes > /run/hwsim/cut-before
        /run/hwsim/store-interact save y > /run/hwsim/cut-progress 2>&1 &
        count=0
        while ! test -f /run/hwsim/cut-reached; do
            count=$((count+1)); test "$count" -lt 30; sleep 1
        done
        test "$(cat /run/hwsim/cut-reached)" = "$2"
        sleep 4
        test "$(grep -c 'stage [0-9]/5, elapsed' /run/hwsim/cut-progress)" -ge 3
        cat /run/hwsim/cut-progress
        block_writes > /run/hwsim/cut-after
        printf 'PERSIST_CUT_WINDOW_BEGIN\n'
        cat /run/hwsim/cut-before /run/hwsim/cut-after
        printf 'PERSIST_CUT_WINDOW_END\nPERSIST_CUT_REACHED=%s\nPERSIST_ACCEPT=PASS\n' "$2"
        ;;
    verify)
        cmp /run/hwsim/boot-before /run/hwsim/boot-after
        /run/hwsim/accept-profile "$2" > /run/hwsim/adopted
        cat /run/hwsim/adopted
        msd-wifi status > /run/hwsim/loaded
        if grep -q ABSENT /run/hwsim/adopted; then
            grep 'RAM profile: absent' /run/hwsim/loaded
        else
            grep 'RAM profile: present' /run/hwsim/loaded
        fi
        block_writes > /run/hwsim/load-after
        cmp /run/hwsim/boot-before /run/hwsim/load-after
        printf 'PERSIST_CUT_REBOOT_WRITES=0\nPERSIST_ACCEPT=PASS\n'
        ;;
    *) exit 1 ;;
esac
