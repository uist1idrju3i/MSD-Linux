#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../../../.." && pwd -P)"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/output-fscmp-v2}"
IMAGES_DIR="${OUTPUT_DIR}/images"
RUNS_ROOT="${QEMU_LOG_DIR:-}"
RUN_QEMU="${REPO_ROOT}/board/cardputerzero/qemu/run-qemu.sh"
TEST_ROOTFS="${IMAGES_DIR}/rootfs.squashfs"
BASE_IMAGE="${IMAGES_DIR}/sdcard.img"
KERNEL="${IMAGES_DIR}/Image"
DTB="${IMAGES_DIR}/bcm2710-rpi-3-b.dtb"

if [[ "${FSCMP_PREFLIGHT_WORKER:-0}" != 1 ]]; then
	exec python3 "${SCRIPT_DIR}/preflight.py" single "$@"
fi

usage()
{
	printf 'Usage: %s <config> <test> <run_id> [--points <entry,...>] [--judgement inline|deferred]\n' \
		"${BASH_SOURCE[0]}" >&2
	exit 2
}

(( $# >= 3 )) || usage
CONFIG=$1
TEST=$2
RUN_ID=$3
T1_POINTS=
JUDGEMENT=inline
shift 3
while (($#)); do
	(( $# >= 2 )) || usage
	case "$1" in
		--points) [[ "$TEST" == T1-sample && -z "$T1_POINTS" ]] || usage; T1_POINTS=$2 ;;
		--judgement) [[ "$2" == inline || "$2" == deferred ]] || usage; JUDGEMENT=$2 ;;
		*) usage ;;
	esac
	shift 2
done
if [[ -n "$T1_POINTS" ]]; then
	[[ "$T1_POINTS" =~ ^[0-9]+(,[0-9]+)*$ ||
		( "$T1_POINTS" == first && "${FSCMP_SMOKE:-0}" == 1 ) ]] || usage
fi
python3 "${SCRIPT_DIR}/preflight.py" validate "$CONFIG" "$TEST" || usage
[[ "$RUN_ID" =~ ^[A-Za-z0-9._-]+$ ]] || usage
[[ "$RUNS_ROOT" = /* ]] || {
	printf 'QEMU_LOG_DIR must be an absolute persistent path\n' >&2
	exit 1
}

RUN_DIR="${RUNS_ROOT}/${RUN_ID}"
if [[ -e "$RUN_DIR" ]]; then
	printf 'Refusing to overwrite run directory %s\n' "$RUN_DIR" >&2
	exit 1
fi
mkdir -p "$RUNS_ROOT"
mkdir "$RUN_DIR"
printf '%s\n' "$JUDGEMENT" >"${RUN_DIR}/.judgement"
exec >>"${RUN_DIR}/host.log" 2>&1
BUILD_DIR="${RUN_DIR}/build"
ROOTFS_DIR="${BUILD_DIR}/rootfs"
mkdir -p "$BUILD_DIR"
QEMU_LOG="${RUN_DIR}/qemu.log"
RUN_START_SECONDS=$SECONDS
VM_PID=
VM_PHASE=
CURRENT_LOG=
LOG_WATCH_PID=
CREDENTIAL_DIR=
TIMING_FD=
TIMING_READ_FD=

timing_mark()
{
	[[ -n "$TIMING_FD" ]] || return 0
	local acknowledgement
	printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "${4:-host}" >&"$TIMING_FD"
	IFS= read -r -t 5 acknowledgement <&"$TIMING_READ_FD" || return 1
	[[ "$acknowledgement" == ok ]]
}
case "$TEST" in
	T1|T1-negative|T1-final|T1-negative-final|T1-sample)
		WORKLOAD_SIZE=t1-reduced
		LOG_BYTES=$((1024 * 1024 * 1024))
		;;
	*)
		WORKLOAD_SIZE=full
		LOG_BYTES=0
		;;
esac
if [[ "${FSCMP_SMOKE:-0}" == 1 ]]; then
	WORKLOAD_SIZE=smoke
fi

field_from_line()
{
	local line=$1 field=$2
	awk -v field="${field}=" '{
		for (i = 1; i <= NF; i++) {
			if (index($i, field) == 1) {
				sub("^" field, "", $i)
				gsub(/\r/, "", $i)
				print $i
				exit
			}
		}
	}' <<<"$line"
}

last_line()
{
	local pattern=$1 file=$2
	[[ -f "$file" ]] || return 0
	grep -aF "$pattern" "$file" | tail -n 1
}

write_summary()
{
	local exit_code=$1 status='' reason='' wall='' workload_size=''
	local t1_summary='' t2_manifest='' t3_line='' t4_result='' t5_result='' t6_read='' t6_scrub=''
	local points='' loss_points='' mount_fail='' fsck_fail='' recovered='' manifest_ok=''
	local setup_points='' setup_mount_fail='' setup_fsck_fail=''
	local quiesce_seconds='' quiesce_write_ios='' quiesce_write_sectors=''
	local write_ios='' write_sectors='' last_write_s='' logical_bytes=''
	local lost_records='' lost_seconds='' fsync_lost='' read_result=''
	local scrub_corrected='' scrub_uncorrectable='' fsck_detection='' repaired=''
	local mkfs_seconds='' mount_seconds='' fsck_seconds='' mem_available_kb=''
	local setup_seconds='' completion_marker='msd.fscmp: finished' line='' ns=''
	local summary_base=${BASE_CONFIG:-$CONFIG}
	local summary_variant=${VARIANT_ID:-none}

	if [[ -f "${RUN_DIR}/run-meta.txt" ]]; then
		wall="$(sed -n 's/^wall_seconds=//p' "${RUN_DIR}/run-meta.txt" | tail -n1)"
		workload_size="$(sed -n 's/^workload_size=//p' "${RUN_DIR}/run-meta.txt" | head -n1)"
	else
		wall=
		workload_size=$WORKLOAD_SIZE
	fi
	if [[ -z "$wall" ]]; then
		if [[ -n "${prep_seconds:-}" ]]; then
			wall=$((prep_seconds + SECONDS))
		else
			wall=$((SECONDS - RUN_START_SECONDS))
		fi
	fi
	case "$TEST" in
		T2|T3) completion_marker='msd.fscmp: recovery_finished' ;;
	esac
	if ((exit_code == 0)) && grep -aFq "$completion_marker" "$QEMU_LOG"; then
		status=ok
	else
		if ((exit_code >= 129 && exit_code <= 255)); then
			reason="terminated_signal_$((exit_code - 128))"
		elif ((exit_code == 0)); then
			reason=guest_finished_marker_missing
		else
			line="$(last_line 'msd.fscmp: error=' "$QEMU_LOG")"
			reason="$(sed -n 's/.*msd\.fscmp: error=//p' <<<"$line" |
				tr ' ,	' '___' | tr -d '\r')"
			[[ -n "$reason" ]] || reason="exit_${exit_code}"
		fi
		status="fail:${reason}"
	fi

	t1_summary="$(last_line 'T1_SUMMARY ' "$QEMU_LOG")"
	points="$(field_from_line "$t1_summary" points)"
	loss_points="$(field_from_line "$t1_summary" loss_points)"
	mount_fail="$(field_from_line "$t1_summary" mount_fail)"
	fsck_fail="$(field_from_line "$t1_summary" fsck_fail)"
	setup_points="$(field_from_line "$t1_summary" setup_points)"
	setup_mount_fail="$(field_from_line "$t1_summary" setup_mount_fail)"
	setup_fsck_fail="$(field_from_line "$t1_summary" setup_fsck_fail)"
	case "$TEST" in
		T1|T1-negative|T1-final|T1-negative-final|T1-sample)
			if [[ -f "$QEMU_LOG" ]]; then
				[[ -n "$points" ]] ||
					points="$(grep -aEc 'T1_POINT ' "$QEMU_LOG" || true)"
				[[ -n "$loss_points" ]] ||
					loss_points="$(awk '/T1_POINT / {
						for (i = 1; i <= NF; i++)
							if ($i == "manifest=no")
								count++
					} END { print count + 0 }' "$QEMU_LOG")"
				[[ -n "$mount_fail" ]] ||
					mount_fail="$(grep -aEc 'T1_POINT .*phase=workload .*mount=no' "$QEMU_LOG" || true)"
				[[ -n "$fsck_fail" ]] ||
					fsck_fail="$(grep -aEc 'T1_POINT .*phase=workload .*fsck=(skipped|[1-9][0-9]*)' "$QEMU_LOG" || true)"
				[[ -n "$setup_points" ]] ||
					setup_points="$(grep -aEc 'T1_POINT .*phase=setup ' "$QEMU_LOG" || true)"
				[[ -n "$setup_mount_fail" ]] ||
					setup_mount_fail="$(grep -aEc 'T1_POINT .*phase=setup .*mount=no' "$QEMU_LOG" || true)"
				[[ -n "$setup_fsck_fail" ]] ||
					setup_fsck_fail="$(grep -aEc 'T1_POINT .*phase=setup .*fsck=(skipped|[1-9][0-9]*)' "$QEMU_LOG" || true)"
			fi
			;;
	esac
	line="$(last_line 'recovery_mount=' "$QEMU_LOG")"
	recovered="$(field_from_line "$line" recovery_mount)"
	t2_manifest="$(last_line 'manifest_ok=' "$QEMU_LOG")"
	manifest_ok="$(field_from_line "$t2_manifest" manifest_ok)"
	line="$(last_line 'QUIESCE_RESULT ' "$QEMU_LOG")"
	quiesce_seconds="$(field_from_line "$line" quiesce_seconds)"
	quiesce_write_ios="$(field_from_line "$line" quiesce_write_ios)"
	quiesce_write_sectors="$(field_from_line "$line" quiesce_write_sectors)"
	t4_result="$(last_line 'T4_RESULT ' "$QEMU_LOG")"
	write_ios="$(field_from_line "$t4_result" write_ios)"
	write_sectors="$(field_from_line "$t4_result" write_sectors)"
	last_write_s="$(field_from_line "$t4_result" last_write_s)"
	if [[ "$TEST" == T5 ]]; then
		t5_result="$(grep -aE 'T5_DEVICE device=loop[0-9]+' "$QEMU_LOG" | head -n1)"
		write_ios="$(field_from_line "$t5_result" write_ios)"
		write_sectors="$(field_from_line "$t5_result" write_sectors)"
		logical_bytes="$(field_from_line "$t5_result" logical_bytes)"
	fi
	t3_line="$(last_line 'T3 lost_records=' "${RUN_DIR}/run-meta.txt")"
	lost_records="$(field_from_line "$t3_line" lost_records)"
	lost_seconds="$(field_from_line "$t3_line" lost_seconds)"
	fsync_lost="$(field_from_line "$t3_line" fsynced_record_loss)"
	t6_read="$(last_line 'T6_READCHECK ' "$QEMU_LOG")"
	line="$(field_from_line "$t6_read" exit)"
	case "$line" in
		0) read_result=ok ;;
		2) read_result=wrong ;;
		3) read_result=eio ;;
		4) read_result=error ;;
		*)
			if [[ -n "$line" ]]; then
				read_result="exit_${line}"
			fi
			;;
	esac
	t6_scrub="$(last_line 'T6_SCRUB_METRICS ' "$QEMU_LOG")"
	scrub_corrected="$(field_from_line "$t6_scrub" corrected)"
	scrub_uncorrectable="$(field_from_line "$t6_scrub" uncorrectable)"
	repaired="$(field_from_line "$t6_scrub" repaired)"
	fsck_detection="$(field_from_line "$(last_line 'T6_FSCK ' "$QEMU_LOG")" result)"
	if [[ "$TEST" == T7 ]]; then
		line="$(grep -a 'TIMER command=mkfs\.' "$QEMU_LOG" | head -n1)"
		ns="$(field_from_line "$line" elapsed_ns)"
		[[ -n "$ns" ]] && mkfs_seconds="$(awk -v ns="$ns" 'BEGIN { printf "%.3f", ns / 1000000000 }')"
		line="$(grep -a 'TIMER command=mount ' "$QEMU_LOG" | head -n1)"
		ns="$(field_from_line "$line" elapsed_ns)"
		[[ -n "$ns" ]] && mount_seconds="$(awk -v ns="$ns" 'BEGIN { printf "%.3f", ns / 1000000000 }')"
		line="$(grep -aE 'TIMER command=(e2fsck|fsck\.f2fs|btrfs)' "$QEMU_LOG" | head -n1)"
		ns="$(field_from_line "$line" elapsed_ns)"
		[[ -n "$ns" ]] && fsck_seconds="$(awk -v ns="$ns" 'BEGIN { printf "%.3f", ns / 1000000000 }')"
		setup_seconds="$(awk '
			/T7_SETUP_DONE/ { complete = 1; exit }
			/TIMER command=/ {
				command = ""
				elapsed_ns = ""
				for (i = 1; i <= NF; i++) {
					if ($i ~ /^command=/) {
						command = $i
						sub(/^command=/, "", command)
					}
					if ($i ~ /^elapsed_ns=/) {
						elapsed_ns = $i
						sub(/^elapsed_ns=/, "", elapsed_ns)
					}
				}
				if (command !~ /^mkfs\./ && command != "mount" && elapsed_ns ~ /^[0-9]+$/) {
					total_ns += elapsed_ns
				}
			}
			END {
				if (complete) {
					printf "%.3f", total_ns / 1000000000
				}
			}
		' "$QEMU_LOG")"
		mem_available_kb="$(sed -n 's/.*T7_MEMAVAILABLE value=\([0-9][0-9]*\) kB.*/\1/p' "$QEMU_LOG" | tail -n1)"
	fi

	printf 'run_id,config,test,status,wall_seconds,workload_size,points,loss_points,mount_fail,fsck_fail,recovered,manifest_ok,quiesce_seconds,quiesce_write_ios,quiesce_write_sectors,write_ios,write_sectors,last_write_s,logical_bytes,lost_records,lost_seconds,fsync_lost,read_result,scrub_corrected,scrub_uncorrectable,fsck_detection,repaired,mkfs_seconds,mount_seconds,fsck_seconds,mem_available_kb,setup_points,setup_mount_fail,setup_fsck_fail,setup_seconds,base_config,variant_id,seed_manifest_sha256,seed_profile,matrix_id,plan_sha256,plan_repetition\n' \
		>"${RUN_DIR}/summary.pending.csv"
	local summary_identity
	summary_identity="$(python3 "${SCRIPT_DIR}/attempt_identity.py" actual "$RUN_DIR")" || return 1
	printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
		"$RUN_ID" "$CONFIG" "$TEST" "$status" "$wall" "$workload_size" \
		"$points" "$loss_points" "$mount_fail" "$fsck_fail" "$recovered" \
		"$manifest_ok" "$quiesce_seconds" "$quiesce_write_ios" \
		"$quiesce_write_sectors" "$write_ios" "$write_sectors" \
		"$last_write_s" "$logical_bytes" "$lost_records" "$lost_seconds" \
		"$fsync_lost" "$read_result" "$scrub_corrected" \
		"$scrub_uncorrectable" "$fsck_detection" "$repaired" \
		"$mkfs_seconds" "$mount_seconds" "$fsck_seconds" \
		"$mem_available_kb" "$setup_points" "$setup_mount_fail" \
		"$setup_fsck_fail" "$setup_seconds" "$summary_base" \
		"$summary_variant" "$summary_identity" >>"${RUN_DIR}/summary.pending.csv"
}

finalize_run()
{
	local exit_code=$?
	local setup_done_wait_seconds=''
	trap - EXIT
	trap '' PIPE
	set +e
	if [[ -n "${VM_PID:-}" ]]; then
		stop_vm abort
		((exit_code != 0)) || exit_code=1
	fi
	if [[ -n "$LOG_WATCH_PID" ]]; then
		kill -TERM "$LOG_WATCH_PID" 2>/dev/null || true
		wait "$LOG_WATCH_PID" 2>/dev/null || true
	fi
	timing_mark begin credential-cleanup cleanup || exit_code=1
	if [[ -n "$CREDENTIAL_DIR" ]]; then
		rm -f -- "$CREDENTIAL_DIR/credential.json"
		rmdir -- "$CREDENTIAL_DIR"
	fi
	timing_mark end credential-cleanup ok || exit_code=1
	[[ ! -f "${RUN_DIR}/log-limit.json" ]] || exit_code=1
	if [[ -f "$QEMU_LOG" && -f "${RUN_DIR}/run-meta.txt" ]]; then
		setup_done_wait_seconds="$(sed -n \
			's/.*setup_done_wait_seconds=\([0-9][0-9]*\).*/\1/p' "$QEMU_LOG" |
			tail -n 1)"
		if [[ -n "$setup_done_wait_seconds" ]]; then
			printf 'setup_done_wait_seconds=%s\n' "$setup_done_wait_seconds" \
				>>"${RUN_DIR}/run-meta.txt"
		fi
		while IFS= read -r line; do
			printf 'variant_readback=%s\n' "${line#*msd.fscmp: }" \
				>>"${RUN_DIR}/run-meta.txt"
		done < <(grep -aE 'msd.fscmp: variant_applied(_by=host)? ' "$QEMU_LOG")
	fi
	if ! write_summary "$exit_code"; then
		printf 'Failed to write summary.csv under %s\n' "$RUN_DIR" >&2
		((exit_code != 0)) || exit_code=1
	fi
	if ! python3 "${SCRIPT_DIR}/judge.py" capture "$RUN_DIR" "$TEST" "$exit_code" \
		--judgement "$JUDGEMENT"; then
		exit_code=1
	fi
	if ! python3 "${SCRIPT_DIR}/supervisor.py" finalize "$RUN_DIR" "$TEST" "$exit_code"; then
		exit_code=1
	fi
	timing_mark end attempt "$([[ "$exit_code" == 0 ]] && printf ok || printf failed)" || exit_code=1
	exit "$exit_code"
}

trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
trap finalize_run EXIT

timing_owner=$PPID
coproc FSCMP_CLOCK { exec python3 "${SCRIPT_DIR}/timing.py" "${RUNS_ROOT}/.timing/${RUN_ID}" --owner "$timing_owner"; }
TIMING_FD=${FSCMP_CLOCK[1]}
TIMING_READ_FD=${FSCMP_CLOCK[0]}
IFS= read -r FSCMP_TIMING_SOCKET <&"$TIMING_READ_FD"
export FSCMP_TIMING_SOCKET
timing_mark begin attempt attempt
export FSCMP_TIMING_PARENT=attempt

python3 "${SCRIPT_DIR}/storage.py" check
python3 "${SCRIPT_DIR}/storage.py" context "$RUN_DIR" "$CONFIG" "$TEST" "$RUN_ID" "$T1_POINTS"
python3 "${SCRIPT_DIR}/storage.py" watch "$RUN_DIR" "$$" &
LOG_WATCH_PID=$!

for required in "$TEST_ROOTFS" "$BASE_IMAGE" "$KERNEL" "$DTB" \
	"${OUTPUT_DIR}/host/bin/unsquashfs" "${OUTPUT_DIR}/host/bin/mksquashfs" \
	"${OUTPUT_DIR}/host/sbin/sfdisk" "${OUTPUT_DIR}/fs-compare/replay-log" \
	"${OUTPUT_DIR}/fs-compare/fs-compare-workload"; do
	[[ -f "$required" ]] || {
		printf 'Required file not found: %s\n' "$required" >&2
		exit 1
	}
done

BASE_CONFIG=$CONFIG
VARIANT_ID=none
VARIANT_KIND=none
VARIANT_VALUE=none
VARIANT_TESTS=none
VARIANT_SOURCE=none
replace_exactly_once()
{
	local text=$1 anchor=$2 replacement=$3 rest=$1 count=0
	[[ -n "$anchor" ]] || return 1
	while [[ "$rest" == *"$anchor"* ]]; do
		count=$((count + 1))
		rest=${rest#*"$anchor"}
	done
	if ((count != 1)); then
		printf 'Variant %s replace anchor must match exactly once (matched %s): %s\n' \
			"$VARIANT_ID" "$count" "$anchor" >&2
		return 1
	fi
	printf '%s\n' "${text/"$anchor"/"$replacement"}"
}

remove_mount_option()
{
	local options=$1 target=$2 option result='' matches=0
	local -a option_list=()
	IFS=, read -r -a option_list <<<"$options"
	for option in "${option_list[@]}"; do
		if [[ "$option" == "$target" ]]; then
			matches=$((matches + 1))
			continue
		fi
		[[ -z "$result" ]] || result+=","
		result+="$option"
	done
	if ((matches != 1)); then
		printf 'Variant %s mount_remove value must match exactly once (matched %s): %s\n' \
			"$VARIANT_ID" "$matches" "$target" >&2
		return 1
	fi
	printf '%s\n' "$result"
}

base_row=
if [[ "$CONFIG" =~ ^P[0-9]{3}$ ]]; then
	variant_row="$(awk -F '\t' -v id="$CONFIG" \
		'$1 == id { print; count++ } END { if (count != 1) exit 1 }' \
		"${SCRIPT_DIR}/fs-compare-phase2-variants.tsv")" || {
		printf 'Variant %s is not defined exactly once\n' "$CONFIG" >&2
		exit 1
	}
	IFS=$'\t' read -r VARIANT_ID BASE_CONFIG VARIANT_KIND VARIANT_VALUE \
		VARIANT_TESTS VARIANT_SOURCE <<<"$variant_row"
	[[ "$VARIANT_ID" == "$CONFIG" ]] || {
		printf 'Variant row does not match requested id %s\n' "$CONFIG" >&2
		exit 1
	}
	base_row="$(awk -F '\t' -v id="$BASE_CONFIG" \
		'$1 == id { print; count++ } END { if (count != 1) exit 1 }' \
		"${SCRIPT_DIR}/fs-compare-configs.tsv")" || {
		printf 'Variant %s base configuration %s is not defined exactly once\n' \
			"$CONFIG" "$BASE_CONFIG" >&2
		exit 1
	}
else
	base_row="$(awk -F '\t' -v id="$CONFIG" \
		'$1 == id { print; count++ } END { if (count != 1) exit 1 }' \
		"${SCRIPT_DIR}/fs-compare-configs.tsv")" || {
		printf 'Configuration %s is not defined exactly once\n' "$CONFIG" >&2
		exit 1
	}
fi
IFS=$'\t' read -r _ SETUP MOUNT_OPTIONS <<<"$base_row"
case "$VARIANT_KIND" in
	none) ;;
	setup_replace|mount_replace)
		[[ "$VARIANT_VALUE" == *'=>'* ]] || {
			printf 'Variant %s replace value is missing =>: %s\n' \
				"$CONFIG" "$VARIANT_VALUE" >&2
			exit 1
		}
		old_value=${VARIANT_VALUE%%=>*}
		new_value=${VARIANT_VALUE#*=>}
		if [[ "$VARIANT_KIND" == setup_replace ]]; then
			SETUP="$(replace_exactly_once "$SETUP" "$old_value" \
				"$new_value")" || exit 1
		else
			MOUNT_OPTIONS="$(replace_exactly_once "$MOUNT_OPTIONS" \
				"$old_value" "$new_value")" || exit 1
		fi
		;;
	mount_add)
		MOUNT_OPTIONS="${MOUNT_OPTIONS},${VARIANT_VALUE}"
		;;
	mount_remove)
		MOUNT_OPTIONS="$(remove_mount_option "$MOUNT_OPTIONS" \
			"$VARIANT_VALUE")" || exit 1
		;;
	post_mount|f2fs_sysfs|queue|sysctl) ;;
	*)
		printf 'Variant %s has unsupported kind: %s\n' \
			"$CONFIG" "$VARIANT_KIND" >&2
		exit 1
		;;
esac
if [[ "$CONFIG" == P* ]]; then
	ROW="$CONFIG"$'\t'"$SETUP"$'\t'"$MOUNT_OPTIONS"$'\t'"$BASE_CONFIG"$'\t'"$VARIANT_KIND"$'\t'"$VARIANT_VALUE"
else
	ROW="$base_row"
fi

unsquashfs="${OUTPUT_DIR}/host/bin/unsquashfs"
mksquashfs="${OUTPUT_DIR}/host/bin/mksquashfs"
sfdisk="${OUTPUT_DIR}/host/sbin/sfdisk"
timing_mark begin rootfs-prepare rootfs
if [[ -n "${FSCMP_ROOTFS_CACHE:-}" ]]; then
	cached_rootfs="$(python3 "${SCRIPT_DIR}/rootfs_cache.py" get \
		--rootfs "$TEST_ROOTFS" --output-dir "$OUTPUT_DIR" --row "$ROW" \
		--image "${FSCMP_CACHE_IMAGE:?}" --cache "$FSCMP_ROOTFS_CACHE")"
	cp -- "$cached_rootfs" "${BUILD_DIR}/rootfs-fs-compare.squashfs"
else
"$unsquashfs" -no-progress -no-xattrs -d "$ROOTFS_DIR" "$TEST_ROOTFS" \
	>"${BUILD_DIR}/unsquashfs.log" 2>&1 ||
	grep -Fq 'failed to change uid and gids' "${BUILD_DIR}/unsquashfs.log"
mkdir -p "${ROOTFS_DIR}/usr/libexec" "${ROOTFS_DIR}/usr/share"
install -m 0755 "${SCRIPT_DIR}/S97zz-fs-compare" \
	"${ROOTFS_DIR}/etc/init.d/S97zz-fs-compare"
install -m 0755 "${SCRIPT_DIR}/fs-compare-guest" \
	"${ROOTFS_DIR}/usr/libexec/fs-compare-guest"
install -m 0755 "${SCRIPT_DIR}/fs-compare-probe" \
	"${ROOTFS_DIR}/usr/libexec/fs-compare-probe"
install -m 0755 "${SCRIPT_DIR}/fs-compare-seed-probe" \
	"${ROOTFS_DIR}/usr/libexec/fs-compare-seed-probe"
install -m 0755 "${OUTPUT_DIR}/fs-compare/replay-log" \
	"${ROOTFS_DIR}/usr/libexec/replay-log"
install -m 0755 "${OUTPUT_DIR}/fs-compare/fs-compare-workload" \
	"${ROOTFS_DIR}/usr/libexec/fs-compare-workload"
python3 "${SCRIPT_DIR}/smoke_profile.py" shell >"${ROOTFS_DIR}/etc/fs-compare-smoke.conf"
install -m 0644 "${SCRIPT_DIR}/fs-compare-configs.tsv" \
	"${ROOTFS_DIR}/usr/share/fs-compare-configs.tsv"
if [[ "$CONFIG" == P* ]]; then
	printf '%s\n' "$ROW" >>"${ROOTFS_DIR}/usr/share/fs-compare-configs.tsv"
fi
rootfs_info="$("$unsquashfs" -s "$TEST_ROOTFS")"
compression="$(awk '$1 == "Compression" { print $2; exit }' <<<"$rootfs_info")"
block_size="$(awk '$1 == "Block" && $2 == "size" { print $3; exit }' <<<"$rootfs_info")"
"$mksquashfs" "$ROOTFS_DIR" "${BUILD_DIR}/rootfs-fs-compare.squashfs" \
	-noappend -all-root -no-xattrs -no-progress -comp "$compression" \
	-b "$block_size" >"${BUILD_DIR}/mksquashfs.log" 2>&1
fi
timing_mark end rootfs-prepare ok

IMAGE="${RUN_DIR}/sdcard.img"
CREDENTIAL_DIR="$(mktemp -d /tmp/fscmp-credentials.XXXXXXXX)"
SEED_NONCE=
timing_mark begin clone clone
if [[ -n "${FSCMP_SEED_CATALOG:-}" ]]; then
	seed_profile=full
	[[ "${FSCMP_SMOKE:-0}" != 1 ]] || seed_profile=smoke
	python3 "${SCRIPT_DIR}/seed.py" trial --catalog "$FSCMP_SEED_CATALOG" \
		--output-dir "$OUTPUT_DIR" --run "$RUN_DIR" --profile "$seed_profile" \
		--credential-store "${FSCMP_SEED_CREDENTIAL_STORE:?}" \
		--credential-file "$CREDENTIAL_DIR/credential.json"
else
	cp --sparse=always "$BASE_IMAGE" "$IMAGE"
fi
timing_mark end clone ok
read -r rootfs_start rootfs_size <<<"$("$sfdisk" --json "$IMAGE" | python3 -c '
import json, sys
parts = json.load(sys.stdin)["partitiontable"]["partitions"]
assert len(parts) == 7, len(parts)
print(parts[4]["start"], parts[4]["size"])
')"
rootfs_bytes=$(stat -c %s "${BUILD_DIR}/rootfs-fs-compare.squashfs")
((rootfs_bytes <= rootfs_size * 512)) || {
	printf 'Experiment rootfs (%s bytes) exceeds rootfs partition (%s bytes)\n' \
		"$rootfs_bytes" "$((rootfs_size * 512))" >&2
	exit 1
}
timing_mark begin rootfs-write rootfs
dd if="${BUILD_DIR}/rootfs-fs-compare.squashfs" of="$IMAGE" bs=512 \
	seek="$rootfs_start" conv=notrunc status=none
# S02 initializes LUKS2+Btrfs only on this disposable image.
if [[ -n "${FSCMP_SEED_CATALOG:-}" ]]; then
	SEED_NONCE="$(python3 "${SCRIPT_DIR}/seed.py" contract "$RUN_DIR")"
else
	truncate -s 8G "$IMAGE"
fi
timing_mark end rootfs-write ok

{
	printf 'config=%s\nbase_config=%s\nvariant_id=%s\nvariant_kind=%s\nvariant_value=%s\nvariant_tests=%s\nvariant_source=%s\ntest=%s\nrun_id=%s\n' \
		"$CONFIG" "$BASE_CONFIG" "$VARIANT_ID" "$VARIANT_KIND" \
		"$VARIANT_VALUE" "$VARIANT_TESTS" "$VARIANT_SOURCE" "$TEST" "$RUN_ID"
	if [[ -n "$T1_POINTS" ]]; then
		printf 'selected_points=%s\n' "$T1_POINTS"
	fi
	printf 'workload_size=%s\n' "$WORKLOAD_SIZE"
	printf 'log_bytes=%s\n' "$LOG_BYTES"
	if [[ "$WORKLOAD_SIZE" == smoke ]]; then
		python3 "${SCRIPT_DIR}/smoke_profile.py" shell
	elif [[ "$WORKLOAD_SIZE" == t1-reduced ]]; then
		printf 'workload_W1_files=50\nworkload_W2_updates=25\nworkload_W3_records=250\nworkload_W3_fsync_every=50\nworkload_W4_bytes=8388608\n'
	else
		printf 'workload_W1_files=200\nworkload_W2_updates=100\nworkload_W3_records=1000\nworkload_W3_fsync_every=50\nworkload_W4_bytes=33554432\n'
	fi
	printf 'base_commit=%s\n' "$(git -C "$REPO_ROOT" rev-parse HEAD)"
	printf 'run_qemu=%s\n' "$RUN_QEMU"
	printf 'rootfs_partition_start=%s\nrootfs_partition_sectors=%s\n' \
		"$rootfs_start" "$rootfs_size"
	printf 'disposable_image_bytes=%s\n' "$(stat -c %s "$IMAGE")"
	printf 'setup_and_options=%s\n' "$ROW"
	printf 'replay_log_source_commit=%s\n' \
		"$(sed -n 's/^commit=//p' "${OUTPUT_DIR}/fs-compare/replay-log.provenance")"
	printf 'replay_log_sha256=%s\n' \
		"$(sha256sum "${OUTPUT_DIR}/fs-compare/replay-log" | cut -d' ' -f1)"
	printf 'workload_sha256=%s\n' \
		"$(sha256sum "${OUTPUT_DIR}/fs-compare/fs-compare-workload" | cut -d' ' -f1)"
} >"${RUN_DIR}/run-meta.txt"
sha256sum "$TEST_ROOTFS" "$BASE_IMAGE" "$KERNEL" "$DTB" "$RUN_QEMU" \
	"${REPO_ROOT}/board/cardputerzero/qemu/serial-session.py" \
	"${BUILD_DIR}/rootfs-fs-compare.squashfs" \
	"${SCRIPT_DIR}/S97zz-fs-compare" "${SCRIPT_DIR}/fs-compare-guest" \
	"${SCRIPT_DIR}/fs-compare-workload.c" "${SCRIPT_DIR}/fs-compare-configs.tsv" \
	"${SCRIPT_DIR}/smoke-profile.json" "${SCRIPT_DIR}/smoke_profile.py" \
	"${SCRIPT_DIR}/fs-compare-phase2-variants.tsv" \
	"${SCRIPT_DIR}/fs-compare.sh" "${SCRIPT_DIR}/fs-compare-build.sh" \
	"${SCRIPT_DIR}/fs-compare.fragment" \
	"${SCRIPT_DIR}/fs-compare.buildroot.fragment" \
	"${SCRIPT_DIR}/supervisor.py" "${SCRIPT_DIR}/fs-compare-matrix.sh" \
	>"${RUN_DIR}/inputs.sha256"

prep_seconds=$SECONDS
printf 'prepare_seconds=%s\n' "$prep_seconds" >>"${RUN_DIR}/run-meta.txt"
SECONDS=0
VM_PID=

start_vm()
{
	local phase=$1
	local phase_dtb="$DTB"
	if [[ "${FSCMP_SMOKE:-0}" == 1 ]]; then
		phase_dtb="${RUN_DIR}/qemu-${phase}.dtb"
		cp "$DTB" "$phase_dtb"
		"${OUTPUT_DIR}/host/bin/fdtput" -t s "$phase_dtb" /cam1_regulator status disabled
		"${OUTPUT_DIR}/host/bin/fdtput" -t s "$phase_dtb" /soc/serial@7e215040 status disabled
		printf 'qemu_dtb_disabled_nodes=/cam1_regulator,/soc/serial@7e215040 phase=%s sha256=%s\n' \
			"$phase" "$(sha256sum "$phase_dtb" | cut -d' ' -f1)" >>"${RUN_DIR}/run-meta.txt"
	fi
	VM_PHASE=$phase
	CURRENT_LOG="${RUN_DIR}/qemu-${phase}.log"
	local append="msd.fscmp=${CONFIG}:${TEST}:${RUN_ID}"
	local seed_options=()
	if [[ -n "$SEED_NONCE" ]]; then
		append+=" msd.fscmp.seed=$SEED_NONCE"
		seed_options+=(--seed-contract "${RUN_DIR}/seed-contract.json")
	fi
	append+=" msd.fscmp.kernel=${FSCMP_EXPECT_KERNEL:?}"
	if [[ "${FSCMP_SMOKE:-0}" == 1 ]]; then
		append+=" msd.fscmp.smoke=1"
		append+=" msd.fscmp.profile=$(python3 "${SCRIPT_DIR}/smoke_profile.py" shell | sed -n 's/^SMOKE_PROFILE_SHA256=//p')"
	fi
	if [[ -n "$T1_POINTS" ]]; then
		append+=" msd.fscmp.points=${T1_POINTS}"
	fi
	if [[ "$phase" == verify ]]; then
		append+=" msd.fscmp.phase=verify"
	fi
	DTB_IMAGE="$phase_dtb" QEMU_COPY_IMAGE=0 QEMU_MACHINE=raspi3b OUTPUT_DIR="$OUTPUT_DIR" \
		QEMU_EXTRA_APPEND="$append" python3 "${SCRIPT_DIR}/supervisor.py" \
		run --credentials "$CREDENTIAL_DIR/credential.json" "${seed_options[@]}" "$RUN_DIR" "$phase" "$TEST" "$RUN_QEMU" "$IMAGE" \
		>"${RUN_DIR}/supervisor-${phase}.log" 2>&1 &
	VM_PID=$!
}

stop_vm()
{
	local mode=${1:-normal} status=0
	if [[ -n "${VM_PID:-}" ]]; then
		if ! python3 "${SCRIPT_DIR}/supervisor.py" request "$RUN_DIR" "$VM_PHASE" "$mode"; then
			kill -TERM "$VM_PID" 2>/dev/null || true
		fi
		wait "$VM_PID" || status=$?
		VM_PID=
		[[ ! -f "$CURRENT_LOG" ]] || cat "$CURRENT_LOG" >>"$QEMU_LOG"
		return "$status"
	fi
}

wait_for_marker()
{
	local marker=$1 timeout=$2
	local deadline=$((SECONDS + timeout))
	while ((SECONDS <= deadline)); do
		if [[ -f "$CURRENT_LOG" ]] && tail -n 1000 "$CURRENT_LOG" | grep -aF "$marker" >/dev/null; then
			return 0
		fi
		if [[ -f "$CURRENT_LOG" ]] && tail -n 1000 "$CURRENT_LOG" | grep -aF 'msd.fscmp: error=' >/dev/null; then
			return 1
		fi
		if [[ -n "${VM_PID:-}" ]] && ! kill -0 "$VM_PID" 2>/dev/null; then
			return 1
		fi
		sleep 1
	done
	printf 'Timed out waiting for %s; see %s\n' "$marker" "$CURRENT_LOG" >&2
	return 1
}

start_vm run
case "$TEST" in
	T2|T3)
		if [[ "$TEST" == T2 ]]; then
			start_marker='msd.fscmp: workload-start'
			delay="$(shuf -i 10-60 -n 1)"
		else
			start_marker='msd.fscmp: writer-start'
			delay="$(shuf -i 30-90 -n 1)"
		fi
		start_marker_timeout=900
		recovery_marker_timeout=900
		timing_mark begin cut-wait cut run
		printf 'start_marker_timeout_seconds=%s\nrecovery_marker_timeout_seconds=%s\n' \
			"$start_marker_timeout" "$recovery_marker_timeout" \
			>>"${RUN_DIR}/run-meta.txt"
		if ! wait_for_marker "$start_marker" "$start_marker_timeout"; then
			stop_vm abort
			exit 1
		fi
		if [[ "${FSCMP_SMOKE:-0}" == 1 ]]; then
			if [[ "$TEST" == T2 ]]; then
				written_marker='msd.fscmp: W4 bytes='
			else
				written_marker='msd.fscmp: T3_FSYNC_ACK seq='
			fi
			if ! wait_for_marker "$written_marker" "$start_marker_timeout"; then
				printf 'Smoke cut requires completed writes and fsync\n' >&2
				stop_vm abort
				exit 1
			fi
			delay=1
		fi
		printf 'power_cut_after_seconds=%s\n' "$delay" | tee -a "${RUN_DIR}/run-meta.txt"
		sleep "$delay"
		timing_mark end cut-wait ok run
		stop_vm cut
		cp "$QEMU_LOG" "${RUN_DIR}/qemu-before-reboot.log"
		start_vm verify
		if ! wait_for_marker 'msd.fscmp: recovery_finished' "$recovery_marker_timeout"; then
			printf 'Recovery did not finish; see %s\n' "$QEMU_LOG" >&2
			stop_vm abort
			exit 1
		fi
		stop_vm
		if [[ "$TEST" == T3 ]]; then
			console_record="$(grep -a 'msd\.fscmp: T3_SEQ seq=' \
				"${RUN_DIR}/qemu-before-reboot.log" | tail -n 1)"
			disk_record="$(grep -a 'msd\.fscmp: T3_DISK last_seq=' \
				"$QEMU_LOG" | tail -n 1)"
			last_console="$(sed -n 's/.*T3_SEQ seq=\([0-9][0-9]*\).*/\1/p' \
				<<<"$console_record")"
			last_console_ns="$(sed -n 's/.*T3_SEQ seq=[0-9][0-9]* monotonic_ns=\([0-9][0-9]*\).*/\1/p' \
				<<<"$console_record")"
			last_disk="$(sed -n 's/.*T3_DISK last_seq=\([0-9][0-9]*\).*/\1/p' \
				<<<"$disk_record")"
			last_disk_ns="$(sed -n 's/.*T3_DISK last_seq=[0-9][0-9]* monotonic_ns=\([0-9][0-9]*\).*/\1/p' \
				<<<"$disk_record")"
			fsync_lost="$(sed -n 's/.*msd\.fscmp: T3_FSYNC_LOST count=\([0-9][0-9]*\).*/\1/p' \
				"$QEMU_LOG" | tail -n 1)"
			[[ -n "$last_console" && -n "$last_console_ns" &&
				-n "$last_disk" && -n "$last_disk_ns" &&
				-n "$fsync_lost" ]] || {
				printf 'Could not derive T3 loss metrics from run logs\n' >&2
				exit 1
			}
			lost_records=$((last_console - last_disk))
			lost_seconds_ns=$((last_console_ns - last_disk_ns))
			lost_seconds="$(awk -v ns="$lost_seconds_ns" \
				'BEGIN { printf "%.3f", ns / 1000000000 }')"
			printf 'T3 lost_records=%s lost_seconds=%s last_console_seq=%s last_disk_seq=%s fsynced_record_loss=%s\n' \
				"$lost_records" "$lost_seconds" "$last_console" \
				"$last_disk" "$fsync_lost" |
				tee -a "${RUN_DIR}/run-meta.txt"
		fi
		;;
	*)
		case "$TEST" in
			T1|T1-negative|T1-final|T1-negative-final|T1-sample)
				case "$BASE_CONFIG" in
					E4|F4|B4) timeout=28800 ;;
					I2) timeout=43200 ;;
					*) timeout=14400 ;;
				esac
				;;
			T4-sync|T4-nosync) timeout=3600 ;;
			T4-idle-control) timeout=1800 ;;
			T6) timeout=1800 ;;
			T7) timeout=7200 ;;
			*) timeout=600 ;;
		esac
		case "$TEST" in
			T1|T1-negative|T1-final|T1-negative-final|T1-sample|T7)
				printf 'test_timeout_seconds=%s\n' "$timeout" |
					tee -a "${RUN_DIR}/run-meta.txt"
				;;
		esac
		if ! wait_for_marker 'msd.fscmp: finished' "$timeout"; then
			printf 'Test did not finish; see %s\n' "$QEMU_LOG" >&2
			stop_vm abort
			exit 1
		fi
		stop_vm
		;;
esac

qemu_seconds=$SECONDS
wall_seconds=$((prep_seconds + qemu_seconds))
printf 'qemu_seconds=%s\nwall_seconds=%s\nqemu_log=%s\n' \
	"$qemu_seconds" "$wall_seconds" "$QEMU_LOG" |
	tee -a "${RUN_DIR}/run-meta.txt"
sha256sum "$QEMU_LOG" >"${RUN_DIR}/qemu.log.sha256"
printf 'Run directory: %s\n' "$RUN_DIR"
