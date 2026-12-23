#!/bin/bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
repo_root="$(cd -- "$script_dir/../../../../.." && pwd)"
parser="${repo_root}/board/cardputerzero/tools/bench/boottime/parse-boottime.py"
output_dir="${OUTPUT_DIR:-${repo_root}/output}"
qemu_system="${QEMU_SYSTEM_AARCH64:-${script_dir}/qemu-no-reboot.sh}"
case_name=
image=
runs=
timeout_seconds=
csv=
log_dir=
expected=
container_id="${CONTAINER_ID:-}"

usage() {
	printf 'Usage: %s --case NAME --image FILE --runs N --timeout SEC --csv FILE --log-dir DIR --expected ready|verity-panic|verity-restart\n' "$0" >&2
}

while (($#)); do
	case "$1" in
		--case) case_name="$2"; shift 2 ;;
		--image) image="$2"; shift 2 ;;
		--runs) runs="$2"; shift 2 ;;
		--timeout) timeout_seconds="$2"; shift 2 ;;
		--csv) csv="$2"; shift 2 ;;
		--log-dir) log_dir="$2"; shift 2 ;;
		--expected) expected="$2"; shift 2 ;;
		*) usage; exit 2 ;;
	esac
done

if [[ -z "$case_name" || -z "$image" || ! "$runs" =~ ^[0-9]+$ ||
	! "$timeout_seconds" =~ ^[0-9]+$ || -z "$csv" || -z "$log_dir" ||
	! -f "$parser" ]]; then
	usage
	exit 2
fi
if [[ "$expected" != ready && "$expected" != verity-panic && "$expected" != verity-restart ]] ||
	((timeout_seconds == 0)); then
	usage
	exit 2
fi
[[ -f "$image" ]]
image_dir="$(cd -- "$(dirname -- "$image")" && pwd)"
case_dir="$(dirname -- "$image_dir")"
case_append="${case_dir}/qemu-extra-append.txt"
[[ -f "$case_append" ]]
extra_append="${QEMU_EXTRA_APPEND:-$(<"$case_append")}"
if [[ -e "$log_dir" || -L "$log_dir" || -e "$csv" || -L "$csv" ]]; then
	printf 'refusing to overwrite existing evidence\n' >&2
	exit 1
fi
mkdir -p "$(dirname "$log_dir")" "$(dirname "$csv")"
mkdir "$log_dir"
run_id="$(date -u +%Y%m%dT%H%M%SZ)-${case_name}-icount"
failed=0

for ((repeat = 0; repeat <= runs; repeat++)); do
	boot_dir="${log_dir}/boot${repeat}"
	serial_log="${boot_dir}/serial-$(basename -- "${ROOT_DEVICE_OVERRIDE:-/dev/dm-0}").log"
	if [[ -e "$boot_dir" ]]; then
		printf 'refusing to overwrite existing evidence: %s\n' "$boot_dir" >&2
		exit 1
	fi
	mkdir -p "$boot_dir"
	: >"${boot_dir}/test-qemu.log"
	start_ns="$(date +%s%N)"
	exit_status=0
	test_env=(
		env
		"OUTPUT_DIR=${output_dir}"
		"QEMU_LOG_DIR=${boot_dir}"
		"ROOT_DEVICE=${ROOT_DEVICE_OVERRIDE:-/dev/dm-0}"
		"QEMU_SYSTEM_AARCH64=${qemu_system}"
		"KERNEL_IMAGE=${image_dir}/Image"
		"DTB_IMAGE=${image_dir}/bcm2710-rpi-cm0.dtb"
		"QEMU_MODULE_TEST="
		"QEMU_BOOT_TIMEOUT=$timeout_seconds"
		"QEMU_ICOUNT=shift=0"
		"QEMU_COPY_IMAGE=1"
		"QEMU_EXTRA_APPEND=${extra_append}"
	)
	monitor=none
	if [[ "$expected" == verity-panic ]]; then
		"${test_env[@]}" "${repo_root}/board/cardputerzero/qemu/test-qemu.sh" "$image" \
			>"${boot_dir}/test-qemu.log" 2>&1 &
		test_pid=$!
		while jobs -pr | grep -Fx "$test_pid" >/dev/null; do
			if [[ -f "$serial_log" ]] &&
				grep -aFq 'Kernel panic' "$serial_log"; then
				monitor=panic-observed
				printf '%s\n' "$monitor" >"${boot_dir}/monitor.log"
				kill -TERM "$test_pid" 2>/dev/null || true
				break
			fi
			sleep 1
		done
		if wait "$test_pid"; then
			exit_status=0
		else
			exit_status=$?
		fi
	else
		if "${test_env[@]}" "${repo_root}/board/cardputerzero/qemu/test-qemu.sh" "$image" \
			>"${boot_dir}/test-qemu.log" 2>&1; then
			exit_status=0
		else
			exit_status=$?
		fi
	fi
	end_ns="$(date +%s%N)"
	wall_ns=$((end_ns - start_ns))
	printf -v wall_seconds '%d.%06d' \
		"$((wall_ns / 1000000000))" "$(((wall_ns % 1000000000) / 1000))"
	python3 "${script_dir}/verdict.py" --serial "$serial_log" \
		--harness "${boot_dir}/test-qemu.log" --expected "$expected" \
		--exit-status "$exit_status" --monitor "$monitor" \
		>"${boot_dir}/functional.json" || failed=1
	timing_status=0
	python3 "$parser" --log "$serial_log" --csv "$csv" --run-id "$run_id" \
		--variant "$case_name" --mode icount --repeat "$repeat" \
		--first-boot "$((repeat == 0 ? 1 : 0))" \
		--wall-seconds "$wall_seconds" --exit-status "$exit_status" \
		>"${boot_dir}/parse.log" 2>&1 || timing_status=$?
	{
		printf 'run_id=%s\nrepeat=%s\nexpected=%s\nexit_status=%s\ntiming_parser_status=%s\n' \
			"$run_id" "$repeat" "$expected" "$exit_status" "$timing_status"
		cat "${boot_dir}/functional.json"
		if [[ -f "$serial_log" ]]; then
			grep -aniE 'MSD/Linux ready|login:|device-mapper: verity|Kernel panic' \
				"$serial_log" || true
		fi
		cat "${boot_dir}/parse.log"
	} >"${boot_dir}/result.txt"
done

if [[ -n "$container_id" ]]; then
	docker stop "$container_id" >/dev/null
	[[ "$(docker inspect -f '{{.State.Running}}' "$container_id")" == false ]]
fi
exit "$failed"
