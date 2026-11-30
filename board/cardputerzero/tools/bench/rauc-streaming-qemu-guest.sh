#!/bin/sh
set -eu
umask 077

sample() {
	awk '/MemTotal:/ {total=$2} /MemAvailable:/ {available=$2} END {printf "used_bytes=%.0f\n", (total-available)*1024}' /proc/meminfo
	for p in 1 2 3 5 6 7; do
		awk -v p="$p" '{printf "p%s_write_sectors=%.0f\n", p, $7}' "/sys/class/block/mmcblk0p$p/stat"
	done
	awk '{printf "sd_write_sectors=%.0f\n", $7}' /sys/class/block/mmcblk0/stat
	if [ -f /run/streaming-interface ]; then
		awk -v iface="$(cat /run/streaming-interface)" -F '[: ]+' '$2==iface {print "rx_bytes=" $3}' /proc/net/dev
	fi
	awk '{print "uptime_seconds=" $1}' /proc/uptime
}

files() {
	find /data/rauc -type f | while IFS= read -r file; do
		printf 'MSD_FILE=%s %s\n' "$(wc -c < "$file")" "$file"
	done
}

readback_reader() {
	for marker in "$2"/.readback.*/hash-input; do
		[ -p "$marker" ] || continue
		for reader in "$1"/[0-9]*; do
			for fd in "$reader"/fd/*; do
				[ "$(readlink "$fd" 2>/dev/null)" = /dev/mmcblk0p3 ] || continue
				read_chars=$(awk '/^rchar:/ {print $2}' "$reader/io" 2>/dev/null) || continue
				case "$read_chars" in ''|*[!0-9]*) continue ;; esac
				if [ "$read_chars" -gt 1048576 ]; then
					printf 'rchar=%s; fd=%s\n' "$read_chars" "$fd"
					return 0
				fi
			done
		done
	done
	return 1
}

case "$1" in
	readback-reader)
		readback_reader "$2" "$3"
		;;
	capabilities)
		test -f /usr/libexec/msd/streaming-original-progress
		grep -q MSD_STREAMING_ADAPTIVE /usr/libexec/msd/rauc-stage-progress
		printf 'MSD_CAPABILITY=adaptive-log-v1\n'
		;;
	snapshot)
		sync
		sample
		files
		;;
	network)
		date -u -s "@$2"
		modprobe cdc_ether
		i=0
		interface=
		while [ -z "$interface" ]; do
			for entry in /sys/class/net/*; do
				driver=$(readlink "$entry/device/driver") || continue
				case "${driver##*/}" in
					cdc_ether|rndis_host|cdc_subset) interface=${entry##*/}; break ;;
				esac
			done
			[ -z "$interface" ] || break
			i=$((i+1)); [ "$i" -lt 30 ] || exit 1
			sleep 1
		done
		printf '%s\n' "$interface" > /run/streaming-interface
		printf 'MSD_INTERFACE=%s\n' "$interface"
		ifconfig "$interface" 10.0.2.15 netmask 255.255.255.0 up
		;;
	control)
		sync
		sample
		dd if=/dev/mmcblk0p3 of=/run/control-sector bs=512 count=1
		dd if=/run/control-sector of=/dev/mmcblk0p3 bs=512 count=1 conv=fsync
		sync
		printf 'MSD_CONTROL_AFTER\n'
		sample
		sleep 5
		printf 'MSD_IDLE_AFTER\n'
		sample
		;;
	install)
		variant=$2
		url=$3
		case "$variant" in
			cold|warm|corrupt) export MSD_STREAMING_ADAPTIVE=1 ;;
		esac
		sync
		printf 'MSD_SAMPLE_BEFORE\n'
		sample
		files
		mkdir /run/streaming-meter
		(
			while [ ! -e /run/streaming-meter/done ]; do
				awk '/MemTotal:/ {t=$2} /MemAvailable:/ {a=$2} END {printf "%.0f\n", (t-a)*1024}' /proc/meminfo
				sleep 0.2
			done
		) > /run/streaming-meter/ram &
		meter=$!
		before=$(awk '{print $7}' /sys/class/block/mmcblk0p3/stat)
		before_root=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
		msd-rauc-update install "$url" < /dev/tty &
		updater=$!
		(
			while kill -0 "$updater" 2>/dev/null; do
				case "$variant" in
					403|429|200|disconnect)
						now=$(awk '{print $7}' /sys/class/block/mmcblk0p3/stat)
						now_root=$(awk '{print $7}' /sys/class/block/mmcblk0p6/stat)
						if [ "$now" -gt "$before" ] || [ "$now_root" -gt "$before_root" ]; then
							printf 'MSD_NETWORK_FAULT_READY=%s; p3=%s; p6=%s\n' "$variant" "$now" "$now_root"
							exit
						fi ;;
					cancel-install)
						now=$(awk '{print $7}' /sys/class/block/mmcblk0p3/stat)
						if [ "$now" -gt "$before" ]; then
							printf 'MSD_CANCEL=install; p3_before=%s; p3_now=%s\n' "$before" "$now"
							kill -TERM "$updater"
							exit
						fi ;;
					cancel-readback)
						if reader_state=$(readback_reader /proc /run/msd-rauc); then
							printf 'MSD_CANCEL=readback; %s\n' "$reader_state"
							kill -TERM "$updater"
							exit
						fi ;;
				esac
				sleep 0.1
			done
		) &
		canceller=$!
		rc=0
		wait "$updater" || rc=$?
		: > /run/streaming-meter/done
		wait "$meter"
		wait "$canceller" || :
		sync
		printf 'MSD_SAMPLE_AFTER\n'
		sample
		files
		if [ "${MSD_STREAMING_ADAPTIVE:-0}" = 1 ] && [ -f /run/streaming-meter/adaptive.log ]; then
			printf 'MSD_ADAPTIVE_LOG_BEGIN\n'
			cat /run/streaming-meter/adaptive.log
			printf '\nMSD_ADAPTIVE_LOG_END\n'
		fi
		awk 'BEGIN {max=0} $1>max {max=$1} END {printf "peak_used_bytes=%.0f\n", max}' /run/streaming-meter/ram
		printf 'MSD_UPDATE_RC=%s\n' "$rc"
		printf 'MSD_BOOTSTATE_BEGIN\n'
		if [ -f /data/rauc/bootstate ]; then cat /data/rauc/bootstate; else echo MSD_BOOTSTATE=absent; fi
		cat /data/rauc/min-version
		printf 'MSD_BOOTSTATE_END\n'
		if [ -f /run/msd-rauc/readback-ok-B ]; then cat /run/msd-rauc/readback-ok-B; fi
		printf 'MSD_PRIMARY=%s\n' "$(/usr/libexec/msd/rauc-bootloader get-primary)"
		if flock -n /run/msd-rauc/update.lock true; then echo MSD_LOCK=free; else echo MSD_LOCK=held; fi
		printf 'MSD_MOUNTS_BEGIN\n'
		cat /proc/self/mountinfo
		printf 'MSD_MOUNTS_END\n'
		resources=clear
		for file in /sys/class/block/dm-*/dm/name /sys/class/block/loop*/loop/backing_file; do
			[ -f "$file" ] || continue
			value=$(cat "$file")
			case "$value" in
				rauc-verity-bundle|/run/rauc/*|/data/rauc/*|/run/msd-rauc/.update.*/*) resources=remaining; echo "MSD_RESOURCE=$value" ;;
			esac
		done
		for file in /sys/class/block/nbd*/pid; do
			[ -f "$file" ] || continue
			value=$(cat "$file")
			case "$value" in ''|0) ;; *) resources=remaining; echo "MSD_RESOURCE=$file:$value" ;; esac
		done
		echo "MSD_RESOURCES=$resources"
		find /data/rauc -type f -exec ls -ln '{}' ';'
		exit "$rc"
		;;
	*) exit 2 ;;
esac
