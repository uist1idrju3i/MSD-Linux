#!/bin/sh
set -eu
block_writes() {
    for file in /sys/class/block/mmcblk0*/stat; do
        printf '%s ' "$file"
        awk '{print $7}' "$file"
    done
}
wait_ready() {
    tries=0
    while ! msd-wifi status > /run/hwsim/status || ! grep -q '^Ready /' /run/hwsim/status; do
        tries=$((tries+1)); test "$tries" -lt 90; sleep 1
    done
}
idle() {
    block_writes > /run/hwsim/after
    sleep 40
    block_writes > /run/hwsim/idle
    cat /run/hwsim/after /run/hwsim/idle
    cmp /run/hwsim/after /run/hwsim/idle
    printf 'PERSIST_AFTER_OPERATION_WRITES=0\n'
}
case "$1" in
    save)
        printf 'PERSIST_CALIBRATION_SECTORS '
        cat /run/hwsim/calibration-before /run/hwsim/calibration-after
        /run/hwsim/helper manage "$2"
        block_writes > /run/hwsim/before-refusal
        /run/hwsim/store-interact save n
        block_writes > /run/hwsim/after-refusal
        cmp /run/hwsim/before-refusal /run/hwsim/after-refusal
        printf 'PERSIST_REFUSAL_WRITES=0\n'
        block_writes > /run/hwsim/save-before
        /run/hwsim/store-interact save y
        block_writes > /run/hwsim/save-after
        printf 'PERSIST_SAVE_WINDOW_BEGIN\n'
        cat /run/hwsim/save-before /run/hwsim/save-after
        printf 'PERSIST_SAVE_WINDOW_END\n'
        stat -c '%u:%g %a %s' /data/etc/msd-network/profile
        idle
        /run/hwsim/helper audit
        printf 'PERSIST_SAVED=PASS\n'
        ;;
    restore)
        wait_ready
        cmp /run/hwsim/boot-before /run/hwsim/boot-after
        block_writes > /run/hwsim/after-auto
        cmp /run/hwsim/boot-after /run/hwsim/after-auto
        printf 'PERSIST_BOOT_LOAD_AUTO_WRITES=0\n'
        /usr/libexec/msd/msd-firewall check
        idle
        /run/hwsim/helper audit
        printf 'PERSIST_RESTORED=PASS\n'
        ;;
    delete)
        block_writes > /run/hwsim/delete-refusal-before
        /run/hwsim/store-interact forget n
        block_writes > /run/hwsim/delete-refusal-after
        cmp /run/hwsim/delete-refusal-before /run/hwsim/delete-refusal-after
        printf 'PERSIST_DELETE_REFUSAL_WRITES=0\n'
        test -f /data/etc/msd-network/profile
        msd-wifi status | grep 'RAM profile: absent'
        block_writes > /run/hwsim/delete-before
        /run/hwsim/store-interact forget y
        block_writes > /run/hwsim/delete-after
        printf 'PERSIST_DELETE_WINDOW_BEGIN\n'
        cat /run/hwsim/delete-before /run/hwsim/delete-after
        printf 'PERSIST_DELETE_WINDOW_END\n'
        test ! -e /data/etc/msd-network/profile
        idle
        printf 'PERSIST_DELETED=PASS\n'
        ;;
    *) exit 1 ;;
esac
