#!/usr/bin/env python3
"""RFC 5011 checks after the existing fresh DNS/NTS acceptance sequence."""
import qemu


CHECKS = r'''
set -eu
anchor=/usr/libexec/msd/msd-dns-anchor
ram=/run/msd-dns/anchor/root.key
saved=/data/msd-dns/root.key
sha256sum "$anchor"
test ! -e "$saved"
grep -q '^;;id: . 1$' "$ram"
grep -q '[[:space:]]IN[[:space:]]*DNSKEY[[:space:]]' "$ram"
test "$(stat -c '%u:%a' "$ram")" = 205:600
printf 'DNS_ANCHOR_RAM_TRACKING=1\n'
/etc/init.d/S48msd-dns stop
cp "$ram" /run/anchor-expected
mkdir /run/anchor-bin
cat > /run/anchor-bin/rauc <<'ANCHOR_RAUC_EOF'
#!/bin/sh
for arg do
    case "$arg" in
        info)
            printf '{"version":"9999999999","hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","images":[{"boot":{"size":8,"checksum":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},{"rootfs":{"size":8,"checksum":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}]}\n'
            exit 0 ;;
        install)
            printf 'DNS_ANCHOR_INSTALL_STUB=1\n' >&2
            exit 17 ;;
    esac
done
exit 18
ANCHOR_RAUC_EOF
chmod 700 /run/anchor-bin/rauc
printf 'test-only bundle\n' > /run/anchor-test.raucb
update_window() {
    if PATH="/run/anchor-bin:$PATH" /usr/sbin/msd-rauc-update install --test-confirm /run/anchor-test.raucb > /run/anchor-update.out 2>&1; then exit 1; fi
    cat /run/anchor-update.out
    grep -q 'DNS_ANCHOR_INSTALL_STUB=1' /run/anchor-update.out
}
update_window
grep -q 'Saving DNS trust anchor / DNS信頼点の保存: 100%' /run/anchor-update.out
cmp "$ram" "$saved"
test "$(stat -c '%u:%a' "$saved")" = 0:600
test "$(stat -c '%u:%a' /data/msd-dns)" = 0:700
printf 'DNS_ANCHOR_OPERATION_CHECKPOINT=1\n'
/usr/sbin/msd-syncfs /data
anchor_snapshot() {
    for part in mmcblk0 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7; do
        printf '%s ' "$part"; awk '{print $5, $7}' /sys/class/block/$part/stat
    done
}
anchor_snapshot > /run/anchor-writes-before
cat /run/dns-writes-after /run/anchor-writes-before
if cmp /run/dns-writes-after /run/anchor-writes-before; then exit 1; fi
sleep 30
anchor_snapshot > /run/anchor-writes-idle
cat /run/anchor-writes-before /run/anchor-writes-idle
cmp /run/anchor-writes-before /run/anchor-writes-idle
printf 'DNS_ANCHOR_WRITE_COUNTER_POSITIVE_AND_IDLE_ZERO=1\n'
inode=$(stat -c '%i' "$saved")
sed -i 's/^;;last_queried:.*/;;last_queried: 12345/' "$ram"
chown 205:205 "$ram"
"$anchor" checkpoint
test "$(stat -c '%i' "$saved")" = "$inode"
cmp /run/anchor-expected "$saved"
printf 'DNS_ANCHOR_PROBE_ONLY_NO_SAVE=1\n'
rm "$ram"
"$anchor" init | tee /run/anchor-init
grep -q '^DNS_ANCHOR_SEED=checkpoint$' /run/anchor-init
cmp "$ram" "$saved"
/usr/sbin/unbound-checkconf
printf 'DNS_ANCHOR_CHECKPOINT_RESTORE=1\n'
printf 'User operation: invalid checkpoint negative control / 利用者の操作: 不正checkpointの負の対照\n'
printf 'invalid checkpoint\n' > "$saved"
cp "$saved" /run/anchor-invalid
rm "$ram"
"$anchor" init > /run/anchor-init 2>&1
cat /run/anchor-init
grep -q '^DNS_ANCHOR_SEED=baseline$' /run/anchor-init
cmp /etc/unbound/root.key "$ram"
cmp /run/anchor-invalid "$saved"
"$anchor" checkpoint | tee /run/anchor-skip
grep -q 'Skipping DNS checkpoint' /run/anchor-skip
grep -q '保存を省略' /run/anchor-skip
update_window
grep -q 'Skipping DNS checkpoint' /run/anchor-update.out
grep -q '保存を省略' /run/anchor-update.out
cmp /run/anchor-invalid "$saved"
printf 'DNS_ANCHOR_INVALID_RETAINED=1\n'
printf 'User operation: prepare checkpoint for restart / 利用者の操作: 再起動用のcheckpointを保存します\n'
cp /run/anchor-expected "$ram"
chown 205:205 "$ram"
rm "$saved"
"$anchor" checkpoint
cmp "$ram" "$saved"
/usr/sbin/msd-syncfs /data
printf 'DNS_CHECKPOINT_REBOOT_SHA256='
sha256sum "$saved" | awk '{print $1}'
printf 'DNS_QEMU_DONE=1\n'
'''


if __name__ == '__main__':
    qemu.NEGATIVES = CHECKS
    qemu.main()
