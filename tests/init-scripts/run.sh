#!/bin/sh
set -eu

REPO_ROOT="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
TEST_DIR="$(mktemp -d)"
STUB_DIR="${TEST_DIR}/bin"
INIT_DIR="${TEST_DIR}/etc/init.d"
STUB_LOG="${TEST_DIR}/commands.log"
CONSOLE="${TEST_DIR}/console"

cleanup() {
	rm -rf "$TEST_DIR"
}
trap cleanup 0
trap 'exit 1' HUP INT TERM

fail() {
	printf 'not ok - %s\n' "$*" >&2
	exit 1
}

mkdir -p "$STUB_DIR" "$INIT_DIR"
# shellcheck disable=SC2016 # The stub retains its runtime arguments.
printf '%s\n' \
	'#!/bin/sh' \
	'name=${0##*/}' \
	'line=$name' \
	'for arg do line="$line <$arg>"; done' \
	'printf "%s\n" "$line" >> "$INIT_SCRIPT_STUB_LOG"' \
	'case "$name" in' \
	'early-io) exit "${INIT_SCRIPT_GATE_STATUS:-0}" ;;' \
	'chmod) exit "${INIT_SCRIPT_AUTH_DIR_STATUS:-0}" ;;' \
	'msd-auth) exit "${INIT_SCRIPT_AUTH_STATUS:-0}" ;;' \
	'grep) exit "${INIT_SCRIPT_PRODUCT_PROFILE:-0}" ;;' \
	'msd-data-boot) case "${1:-}" in health) exit "${INIT_SCRIPT_HEALTH_STATUS:-0}" ;; *) exit "${INIT_SCRIPT_BOOT_STATUS:-0}" ;; esac ;;' \
	'msd-firewall) exit "${INIT_SCRIPT_FIREWALL_STATUS:-0}" ;;' \
	'sleep) if [ "${INIT_SCRIPT_STOP_TEST:-0}" = 1 ]; then kill -TERM "$PPID"; exit 0; fi; exec /bin/sleep 60 ;;' \
	'cat) exec /bin/cat "$@" ;;' \
	'awk) case "${2:-}" in /proc/self/mountinfo) exit "${INIT_SCRIPT_MACHINE_ID_MOUNT_STATUS:-0}" ;; esac ;;' \
	'install) exit "${INIT_SCRIPT_INSTALL_STATUS:-0}" ;;' \
	'msd-boot-info) printf "slot=A\ntryboot=%s\n" "${INIT_SCRIPT_TRYBOOT:-0}" ;;' \
	'rauc-bootloader) [ "$1" != get-pending ] || printf "A\n" ;;' \
	'rauc-version) case "$*" in "reconcile --check") exit 1 ;; esac ;;' \
	'rauc) exit "${INIT_SCRIPT_COMMIT_STATUS:-0}" ;;' \
	'esac' \
	'exit 0' > "$STUB_DIR/stub"
chmod +x "$STUB_DIR/stub"
ln -s "$(command -v setsid)" "$STUB_DIR/setsid"

for command in \
	msd-data-boot watchdog mkdir dd od tr cmp mkfs.ext4 fsck.ext4 mount awk msd-data-grow \
	loadkeys mv rm msd-hwinfo touch sed lsmod modprobe cat msd-boot-info reboot rauc-bootloader rauc-version rauc flock \
	dmesg grep tail insmod umount wc sync sleep df dumpe2fs msd-syncfs early-io chmod msd-auth msd-firewall install; do
	ln -s stub "$STUB_DIR/$command"
done

# shellcheck disable=SC2016 # The fixture script must retain its variable expansion.
printf '%s\n' \
	'#!/bin/sh' \
	'printf "probe <%s>\n" "$*" >> "$INIT_SCRIPT_STUB_LOG"' \
	> "$INIT_DIR/S01probe"
chmod +x "$INIT_DIR/S01probe"

for script in \
	board/cardputerzero/rootfs-overlay/etc/init.d/S01msd-watchdog \
	board/cardputerzero/rootfs-overlay/etc/init.d/S02a-msd-early-io \
	board/cardputerzero/rootfs-overlay/etc/init.d/S02msd-data \
	board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay \
	board/cardputerzero/rootfs-overlay/etc/init.d/S04msd-auth \
	board/cardputerzero/rootfs-overlay/etc/init.d/S04msd-keymap \
	board/cardputerzero/rootfs-overlay/etc/init.d/S97msd-hwinfo \
	board/cardputerzero/rootfs-overlay/etc/init.d/S98msd-ready \
	board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health \
	board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-zram \
	board/cardputerzero/tools/bench/boottime/rcS \
	board/cardputerzero/tools/bench/boottime/S99zz-boottime-dump \
	board/cardputerzero/tools/bench/s3/S02zz-s3verify \
	board/cardputerzero/tools/bench/s3/S06msd-s3bench \
	board/cardputerzero/tools/bench/S97msd-s6-hardening-check
do
	source="${REPO_ROOT}/${script}"
	copy="${TEST_DIR}/$(basename "$script")"
	sh -n "$source" || fail "syntax error in $script"
	sed \
		-e "s|/dev/console|${CONSOLE}|g" \
		-e "s|/dev/kmsg|${CONSOLE}|g" \
		-e "s|/etc/init.d|${INIT_DIR}|g" \
		-e "s|/usr/sbin/msd-data-boot|${STUB_DIR}/msd-data-boot|g" \
		-e "s|/usr/sbin/msd-auth|${STUB_DIR}/msd-auth|g" \
		-e "s|/run/msd-early-io/state|${TEST_DIR}/early-state|g" \
		-e "s|/run/msd-ready|${TEST_DIR}/ready|g" \
		-e "s|/usr/sbin/msd-syncfs|${STUB_DIR}/msd-syncfs|g" \
		-e "s|/usr/libexec/msd/early-io|${STUB_DIR}/early-io|g" \
		-e "s|/usr/libexec/msd/rauc-bootloader|${STUB_DIR}/rauc-bootloader|g" \
		-e "s|/usr/libexec/msd|${STUB_DIR}|g" \
		-e "s|/usr/lib/msd/version|${TEST_DIR}/version|g" \
		-e "s|/data/etc|${TEST_DIR}/data/etc|g" \
		-e "s|/usr/sbin/msd-hwinfo|${STUB_DIR}/msd-hwinfo|g" \
		"$source" > "$copy"
	for action in stop restart; do
		: > "$STUB_LOG"
		if ! PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
			/bin/sh "$copy" "$action" >/dev/null 2>&1; then
			fail "$script $action returned nonzero"
		fi
		[ ! -s "$STUB_LOG" ] || fail "$script $action ran commands: $(cat "$STUB_LOG")"
	done
	printf 'ok - %s ignores stop and restart\n' "$script"
done

data_init="${TEST_DIR}/S02msd-data"
ln -s "$(command -v find)" "$STUB_DIR/find"
check_etc_warning() {
	PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
		/bin/sh "$TEST_DIR/S03msd-etc-overlay" start >"$TEST_DIR/etc.log" 2>&1 || fail 'S03 failed'
	if grep -Fq 'files are ignored.' "$TEST_DIR/etc.log"; then
		[ "$1" = yes ] || fail 'S03 warned without ignored files'
	else
		[ "$1" = no ] || fail 'S03 did not warn about ignored files'
	fi
}
check_etc_warning no
mkdir -p "$TEST_DIR/data/etc/msd-auth" "$TEST_DIR/data/etc/empty"
check_etc_warning no
touch "$TEST_DIR/data/etc/msd-auth/muromi.hash"
check_etc_warning no
for extra in shadow .hidden msd-auth/extra; do
	touch "$TEST_DIR/data/etc/$extra"
	check_etc_warning yes
	rm "$TEST_DIR/data/etc/$extra"
done
ln -s /nonexistent "$TEST_DIR/data/etc/unknown-link"
check_etc_warning yes
rm "$TEST_DIR/data/etc/unknown-link"
check_etc_warning no
printf 'ok - S03 warns only for unknown files, including hidden, nested and dangling symlinks\n'

run_systemd_etc() {
	: > "$STUB_LOG"
	MSD_SYSTEMD_ETC=1 PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
		INIT_SCRIPT_MACHINE_ID_MOUNT_STATUS="$1" INIT_SCRIPT_INSTALL_STATUS="$2" INIT_SCRIPT_STOP_TEST=1 \
		/bin/sh "$TEST_DIR/S03msd-etc-overlay" start >"$TEST_DIR/etc.log" 2>&1
}
run_systemd_etc 0 0 || fail 'S03 failed to move the transient machine ID'
awk '
	/^install <-m> <0444> <\/etc\/machine-id> <\/run\/etc-overlay\/merged\/machine-id>$/ { copy = NR }
	/^umount <\/etc\/machine-id>$/ { unmount = NR }
	/^mount <-o> <bind> <\/run\/etc-overlay\/merged> <\/etc>$/ { overlay = NR }
	END { exit !(copy && copy < unmount && unmount < overlay) }
' "$STUB_LOG" || fail 'S03 hid the transient mount before copying its ID and unmounting it'
run_systemd_etc 1 0 || fail 'S03 failed without a transient machine ID'
if grep -q 'machine-id>' "$STUB_LOG"; then fail 'S03 changed an unmounted machine ID'; fi
if run_systemd_etc 0 1; then fail 'S03 continued after failing to copy the transient machine ID'; fi
if grep -q '^umount </etc/machine-id>$' "$STUB_LOG"; then fail 'S03 removed the original machine ID after a failed copy'; fi
printf 'ok - S03 preserves the systemd machine ID without hiding its mount\n'

run_data_init() {
	: > "$STUB_LOG"
	PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
		/bin/sh "$data_init" start >"${TEST_DIR}/data.log" 2>&1
}

printf 'ready\n' >"$TEST_DIR/early-state"
run_data_init || fail 'product data startup failed'
grep -Fxq 'msd-data-boot <start> <product>' "$STUB_LOG" ||
	fail 'product mode not selected'
grep -Fxq 'chmod <0700> </run/msd-auth>' "$STUB_LOG" ||
	fail 'RAM auth directory mode not set'
printf 'hardware-absent-qemu\n' >"$TEST_DIR/early-state"
run_data_init || fail 'qemu data startup failed'
grep -Fxq 'msd-data-boot <start> <qemu>' "$STUB_LOG" ||
	fail 'qemu mode not selected'
for fault in gate coordinator state auth_directory; do
	: >"$STUB_LOG"
	printf 'ready\n' >"$TEST_DIR/early-state"
	auth_dir_status=0
	case "$fault" in
		gate) gate_status=1; boot_status=0 ;;
		coordinator) gate_status=0; boot_status=1 ;;
		state) gate_status=0; boot_status=0; printf 'invalid\n' >"$TEST_DIR/early-state" ;;
		auth_directory) gate_status=0; boot_status=0; auth_dir_status=1 ;;
	esac
	set +e
	timeout 0.3 env PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
		INIT_SCRIPT_GATE_STATUS="$gate_status" INIT_SCRIPT_BOOT_STATUS="$boot_status" \
		INIT_SCRIPT_AUTH_DIR_STATUS="$auth_dir_status" \
		/bin/sh "$data_init" start >"${TEST_DIR}/data.log" 2>&1
	status=$?
	set -e
	[ "$status" -eq 124 ] || fail "$fault failure exited instead of waiting"
	grep -Fq 'Boot stopped. Safe to power off.' "$TEST_DIR/data.log" ||
		fail "$fault failure did not report stop"
	if [ "$fault" != coordinator ] && grep -Fq msd-data-boot "$STUB_LOG"; then
		fail "$fault failure reached coordinator"
	fi
done
if awk '$2 == "/data" { found=1 } END { exit !found }' \
	"$REPO_ROOT/board/cardputerzero/rootfs-overlay/etc/fstab"; then
	fail 'fstab still mounts data'
fi
printf 'ok - S02 selects fixed product/qemu mode and waits on gate/state/coordinator failure\n'

auth_init="${TEST_DIR}/S04msd-auth"
for state in ready hardware-absent-qemu; do
	printf '%s\n' "$state" >"$TEST_DIR/early-state"
	: >"$STUB_LOG"
	PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" INIT_SCRIPT_PRODUCT_PROFILE=1 \
		/bin/sh "$auth_init" start || fail 'auth initialization failed'
	case "$state" in ready) mode=product ;; *) mode=qemu ;; esac
	grep -Fxq "msd-auth <initialize> <$mode>" "$STUB_LOG" || fail 'auth mode not selected'
done
for fault in state helper; do
	printf 'ready\n' >"$TEST_DIR/early-state"
	: >"$STUB_LOG"
	auth_status=0
	case "$fault" in state) printf 'invalid\n' >"$TEST_DIR/early-state" ;; helper) auth_status=1 ;; esac
	set +e
	timeout 0.3 env PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" INIT_SCRIPT_PRODUCT_PROFILE=1 \
		INIT_SCRIPT_AUTH_STATUS="$auth_status" /bin/sh "$auth_init" start >"${TEST_DIR}/auth.log" 2>&1
	status=$?
	set -e
	[ "$status" -eq 124 ] || fail 'auth failure continued boot'
	grep -Fq 'Password setup incomplete. Safe to power off.' "$TEST_DIR/auth.log" || fail 'auth failure not reported'
done
: >"$STUB_LOG"
PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" /bin/sh "$auth_init" start || fail 'dev auth skip failed'
if grep -Fq 'msd-auth <initialize>' "$STUB_LOG"; then fail 'dev auth initialized product account'; fi
printf 'ok - S04 selects product/qemu, skips dev and stops on state/helper failure\n'

health_init="${TEST_DIR}/S99msd-health"
mkdir -p "$TEST_DIR/rauc-run"
printf '1\n' > "$TEST_DIR/version"
for fault in none mount ready commit firewall; do
	: >"$STUB_LOG"
	touch "$TEST_DIR/ready"
	health_status=0
	commit_status=0
	firewall_status=0
	[ "$fault" != mount ] || health_status=1
	[ "$fault" != commit ] || commit_status=1
	[ "$fault" != firewall ] || firewall_status=1
	[ "$fault" != ready ] || rm "$TEST_DIR/ready"
	set +e
	PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" \
		MSD_RAUC_RUN_DIR="$TEST_DIR/rauc-run" \
		INIT_SCRIPT_TRYBOOT=1 INIT_SCRIPT_HEALTH_STATUS="$health_status" \
		INIT_SCRIPT_FIREWALL_STATUS="$firewall_status" \
		INIT_SCRIPT_COMMIT_STATUS="$commit_status" /bin/sh "$health_init"
	status=$?
	set -e
	if [ "$fault" = none ]; then
		[ "$status" -eq 0 ] || fail 'valid health was rejected'
		grep -Fq 'rauc <--conf=/usr/lib/rauc/system.conf> <status> <mark-good> <booted>' "$STUB_LOG" ||
			fail 'valid health did not mark good'
		grep -Fq 'rauc-version <raise> <1>' "$STUB_LOG" || fail 'valid health did not raise floor'
	else
		[ "$status" -eq 1 ] || fail "health $fault failure accepted"
		if [ "$fault" = firewall ]; then
			if grep -Fq reboot "$STUB_LOG"; then fail 'firewall failure rebooted instead of continuing boot'; fi
		else
			grep -Fq reboot "$STUB_LOG" || fail "health $fault failure did not reboot"
		fi
		if [ "$fault" != commit ] && grep -Fq '<mark-good>' "$STUB_LOG"; then
			fail "health $fault failure reached commit"
		fi
	fi
done
: >"$STUB_LOG"
PATH="$STUB_DIR" INIT_SCRIPT_STUB_LOG="$STUB_LOG" /bin/sh "$health_init"
if grep -Eq 'msd-data-boot|mark-good|<raise>|reboot' "$STUB_LOG"; then
	fail 'normal boot performed tryboot commit checks'
fi
grep -Fq 'rauc-version <reconcile> <--check>' "$STUB_LOG" || fail 'normal boot did not check recovery'
printf 'ok - health gates RAUC mark-good and floor raise; normal boot only checks recovery\n'

"${CC:-cc}" -Wall -Wextra -Werror \
	"$REPO_ROOT/package/msd-syncfs/msd-syncfs.c" \
	"$REPO_ROOT/tests/init-scripts/syncfs-faults.c" \
	-Wl,--wrap=syncfs -Wl,--wrap=close -o "$TEST_DIR/msd-syncfs"
"$TEST_DIR/msd-syncfs" "$TEST_DIR" || fail 'syncfs helper rejected a directory'
for fault in syncfs close; do
	if SYNCFS_TEST_FAULT="$fault" "$TEST_DIR/msd-syncfs" "$TEST_DIR" \
		>"$TEST_DIR/helper.log" 2>&1; then
		fail "helper hid $fault failure"
	fi
	grep -Fq "msd-syncfs: $fault:" "$TEST_DIR/helper.log" ||
		fail "helper did not diagnose $fault failure"
done
if "$TEST_DIR/msd-syncfs" "$TEST_DIR/missing" >"$TEST_DIR/helper.log" 2>&1; then
	fail 'helper accepted a missing directory'
fi
grep -Fq "$TEST_DIR/missing:" "$TEST_DIR/helper.log" || fail 'helper hid open failure'
if "$TEST_DIR/msd-syncfs" "$STUB_LOG" >"$TEST_DIR/helper.log" 2>&1; then
	fail 'helper accepted a regular file'
fi
if "$TEST_DIR/msd-syncfs" >"$TEST_DIR/helper.log" 2>&1; then
	fail 'helper accepted no argument'
fi
grep -Fq 'Usage: msd-syncfs DIRECTORY' "$TEST_DIR/helper.log" || fail 'missing helper usage'
if "$TEST_DIR/msd-syncfs" "$TEST_DIR" extra >"$TEST_DIR/helper.log" 2>&1; then
	fail 'helper accepted extra arguments'
fi
printf 'ok - syncfs helper validates input and reports writeback errors\n'

python3 "$REPO_ROOT/tests/init-scripts/data-image.py"
python3 "$REPO_ROOT/tests/msd-ready/run.py"
python3 "$REPO_ROOT/tests/msd-firewall/run.py"
printf 'All init-script host tests passed.\n'
