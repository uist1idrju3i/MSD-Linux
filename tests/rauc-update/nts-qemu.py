#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('nts_qemu', ROOT / 'tests/msd-time/qemu.py')
qemu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qemu)

REFUSAL = r'''
url=https://github.com/uist1idrju3i/MSD-Linux/releases/download/v0.0.0/nts-gate-nonexistent.raucb
code=0
/usr/sbin/msd-rauc-update install --test-confirm "$url" > /run/nts-update-before.log 2>&1 || code=$?
cat /run/nts-update-before.log
test "$code" -eq 75
grep -q 'NTS time synchronization required' /run/nts-update-before.log
grep -q 'NTS時刻同期が必要' /run/nts-update-before.log
test ! -e /run/msd-rauc
printf 'HTTPS_BEFORE_SYNC_EXIT=%s\n' "$code"
'''

FORGERY = r'''
rm -f /run/nts-forger-not-running.pid
code=0
start-stop-daemon -S -p /run/nts-forger-not-running.pid -c muromi -x /bin/sh -- -c '
    test "$(id -u)" -eq 1000 || exit 77
    printf "NTS_FORGER_UID=%s\n" "$(id -u)"
    if (printf forged > /run/msd-time/sync-state); then exit 0; else exit 73; fi
' > /run/nts-forger.log 2>&1 || code=$?
cat /run/nts-forger.log
test "$code" -eq 73
grep -q NTS_FORGER_UID=1000 /run/nts-forger.log
printf 'NTS_STATE_NON_ROOT_FORGERY_REFUSED=1\n'
'''

ACCEPTANCE = r'''
i=0
while ! /usr/libexec/msd/msd-time-state; do
    test "$i" -lt 240
    sleep 5
    i=$((i+1))
done
/run/nts-query --trace || :
stat -c 'NTS_STATE_OWNER_MODE_SIZE=%u:%a:%s' /run/msd-time/sync-state
''' + FORGERY + r'''
/usr/libexec/msd/msd-time-state
code=0
MSD_RAUC_TEST_NETWORK_LIMIT=30 MSD_RAUC_TEST_NETWORK_GRACE=1 /usr/sbin/msd-rauc-update install --test-confirm "$url" > /run/nts-update-after.log 2>&1 || code=$?
cat /run/nts-update-after.log
test "$code" -ne 75
test "$code" -ne 0
grep -q 'Verifying bundle signature' /run/nts-update-after.log
printf 'HTTPS_AFTER_SYNC_EXIT=%s SIGNATURE_STAGE_REACHED=1\n' "$code"
kill -STOP "$pid"
sleep 5
if /usr/libexec/msd/msd-time-state; then exit 1; fi
printf 'NTS_STALE_STATE_REFUSED=1\n'
kill -CONT "$pid"
sleep 3
/usr/libexec/msd/msd-time-state
printf 'NTS_QEMU_SYNCHRONIZED=1\n'
'''

qemu.PROBE = qemu.PROBE.replace("date -u -s '@APPROXIMATE@'", REFUSAL + "date -u -s '@APPROXIMATE@'")
if '--forgery-only' in sys.argv:
    sys.argv.remove('--forgery-only')
    ACCEPTANCE = r'''
i=0
while [ ! -s /run/msd-time/sync-state ]; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
stat -c 'NTS_STATE_OWNER_MODE_SIZE=%u:%a:%s' /run/msd-time/sync-state
''' + FORGERY
start = qemu.PROBE.index('\nsynced=0\n')
end = qemu.PROBE.index('\ntest "$(awk', start)
qemu.PROBE = qemu.PROBE[:start] + '\n' + ACCEPTANCE + qemu.PROBE[end:]

if __name__ == '__main__':
    qemu.main()
