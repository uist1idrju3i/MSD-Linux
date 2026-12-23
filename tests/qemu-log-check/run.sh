#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
CHECKER="${REPO_ROOT}/board/cardputerzero/qemu/check-serial-log.sh"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
LOG_FILE="${TEMP_DIR}/serial.log"

printf '%s\n' \
	'[    1.231933] WARNING: CPU: 0 PID: 1 at arch/arm64/mm/ioremap.c:27 __ioremap_prot+0x70/0xc0' \
	'[    1.237818] Call trace:' \
	'[    1.237984] __ioremap_prot+0x70/0xc0 (P)' \
	'[    1.238154] brcmvirt_gpio_probe+0x230/0x300' \
	'[    1.241339] ---[ end trace 0000000000000000 ]---' >"$LOG_FILE"
"$CHECKER" "$LOG_FILE"

printf '%s\n' \
	'[    2.226999] mmc-bcm2835 3f300000.mmcnr: mmc_debug:0 mmc_debug2:0' >"$LOG_FILE"
"$CHECKER" "$LOG_FILE"

printf '%s\n' 'mount: mounting /dev/mmcblk0p7 on /data failed' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted a /data mount failure.\n' >&2
	exit 1
fi

if ! printf '%s\n' "$output" | grep -F 'mount: mounting /dev/mmcblk0p7 on /data failed' >/dev/null; then
	printf 'Serial log checker did not print the matching /data mount failure.\n' >&2
	exit 1
fi

printf '%s\n' '/usr/sbin/msd-data-grow: line 25: sfdisk: not found' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted a missing sfdisk command.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -F '/usr/sbin/msd-data-grow: line 25: sfdisk: not found' >/dev/null; then
	printf 'Serial log checker did not print the missing sfdisk command.\n' >&2
	exit 1
fi

printf '%s\n' 'msd-data-grow failed; keeping /data mounted.' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted an msd-data-grow failure.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -F 'msd-data-grow failed; keeping /data mounted.' >/dev/null; then
	printf 'Serial log checker did not print the msd-data-grow failure.\n' >&2
	exit 1
fi

printf '%s\n' '[    4.589263] msd-keymap: failed to load /usr/share/keymaps/tca8418_keypad_m5stack_keymap.map' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted an msd-keymap failure.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -F 'msd-keymap: failed to load' >/dev/null; then
	printf 'Serial log checker did not print the msd-keymap failure.\n' >&2
	exit 1
fi

printf '%s\n' \
	"Starting network: ifup: can't open '/var/run/ifstate.new': No such file or directory FAIL" \
	'FAIL' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted an init-script failure.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -F "Starting network: ifup: can't open '/var/run/ifstate.new': No such file or directory FAIL" >/dev/null; then
	printf 'Serial log checker did not print the failed init-script status.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -Fx 'FAIL' >/dev/null; then
	printf 'Serial log checker did not print a standalone failure status.\n' >&2
	exit 1
fi

printf '%s\n' \
	'[    2.816830] Internal error: Oops: 0000000096000007 [#1] SMP' \
	'[    2.832438] Call trace:' >"$LOG_FILE"
if output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker accepted an unrelated Oops.\n' >&2
	exit 1
fi
if ! printf '%s\n' "$output" | grep -F 'Internal error: Oops' >/dev/null; then
	printf 'Serial log checker did not print the unrelated Oops.\n' >&2
	exit 1
fi

printf '%s\n' \
	'run-qemu: version=QEMU emulator version 11.1.3' \
	'run-qemu: machine=raspi3ap memory=512M icount=off' \
	'run-qemu: sha256 7509e4fb7f5b6145c903909d82fb0d45e6e65e95303821c326eba5bf4b408a14  /work/output/qemu-powerfail/powerfail-raspi3ap.dtb' >"$LOG_FILE"
if ! output="$("$CHECKER" "$LOG_FILE" 2>&1)"; then
	printf 'Serial log checker rejected run-qemu.sh provenance lines:\n%s\n' "$output" >&2
	exit 1
fi

for diagnostic in \
	'Boot stopped. Safe to power off.' \
	'Boot stopped. LCD console unavailable. Safe to power off.' \
	'harness: secret disclosure; transcript withheld' \
	'BTRFS error (device dm-0): corrupt leaf' \
	'device-mapper: table: failed to create target' \
	'mount: mounting /dev/mapper/msd-data on /data failed'; do
	printf '%s\n' "$diagnostic" >"$LOG_FILE"
	if "$CHECKER" "$LOG_FILE" >/dev/null; then
		printf 'Serial checker accepted a new boot failure.\n' >&2
		exit 1
	fi
done
printf '%s\n' 'msd-data: /data btrfs noatime,nodev,nosuid,compress=zstd:3' >"$LOG_FILE"
"$CHECKER" "$LOG_FILE"
printf 'QEMU serial-log negative test passed.\n'
