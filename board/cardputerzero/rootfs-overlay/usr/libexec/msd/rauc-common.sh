#!/bin/sh

DT_DIR=${MSD_RAUC_DT_DIR:-/proc/device-tree/chosen/bootloader}
CMDLINE_PATH=${MSD_RAUC_CMDLINE_PATH:-/proc/cmdline}
ROOT_PATH=${MSD_RAUC_ROOT_PATH:-/}
SYS_BLOCK_DIR=${MSD_RAUC_SYS_BLOCK_DIR:-/sys/class/block}

read_be32() {
	[ -r "$1" ] || die "cannot read $1"
	hex=$(od -An -v -t x1 "$1" | tr -d '[:space:]') || die "cannot decode $1"
	[ "${#hex}" -eq 8 ] || die "invalid 32-bit property"
	case "$hex" in *[!0123456789abcdefABCDEF]*) die "invalid property" ;; esac
	printf '%d\n' "0x$hex"
}

read_autoboot() {
	[ -f "$P1_MOUNT/autoboot.txt" ] || die "missing autoboot.txt"
	pair=$(awk '
		BEGIN { section="all" }
		{ sub(/\r$/, ""); gsub(/^[ \t]+|[ \t]+$/, "") }
		/^($|#)/ { next }
		/^\[all\]$/ { section="all"; next }
		/^\[tryboot\]$/ { section="tryboot"; next }
		{
			n=split($0, field, "=")
			if (n != 2) exit 1
			if (field[1] == "tryboot_a_b" && section == "all") {
				if (++enabled != 1 || field[2] != "1") exit 1
			} else if (field[1] == "boot_partition" && section == "all") {
				if (++defaults != 1) exit 1
				primary=field[2]
			} else if (field[1] == "boot_partition" && section == "tryboot") {
				if (++trials != 1) exit 1
				trial=field[2]
			} else exit 1
		}
		END {
			if (enabled != 1 || defaults != 1 || trials != 1 ||
			    !((primary == "2" && trial == "3") || (primary == "3" && trial == "2"))) exit 1
			print primary ":" trial
		}' "$P1_MOUNT/autoboot.txt") || die "invalid autoboot.txt"
	DEFAULT_PARTITION=${pair%:*}
	# shellcheck disable=SC2034
	TRYBOOT_PARTITION=${pair#*:}
	# shellcheck disable=SC2034
	case "$DEFAULT_PARTITION" in 2) PRIMARY=A ;; 3) PRIMARY=B ;; *) die "invalid primary" ;; esac
}

validate_current() {
	CURRENT=$(awk '
		{ for (i=1; i<=NF; i++) if ($i ~ /^rauc[.]slot=/) {
			count++; slot=substr($i, 11)
		} }
		END { if (count != 1 || slot !~ /^(A|B)$/) exit 1; print slot }
		' "$CMDLINE_PATH") || die "missing or ambiguous rauc.slot"
	partition=$(read_be32 "$DT_DIR/partition")
	TRYBOOT=$(read_be32 "$DT_DIR/tryboot")
	case "$TRYBOOT" in 0|1) ;; *) die "invalid tryboot property" ;; esac
	case "$CURRENT:$partition" in A:2|B:3) ;; *) die "cmdline and DT disagree" ;; esac
	root_dev=${MSD_RAUC_ROOT_DEV:-$(stat -c '%d' "$ROOT_PATH")} || die "cannot read root st_dev"
	case "$root_dev" in ''|*[!0123456789]*) die "invalid root st_dev" ;; esac
	[ "${#root_dev}" -le 18 ] || die "root st_dev is too large"
	major=$(( ((root_dev >> 8) & 4095) | ((root_dev >> 32) & 4294963200) ))
	minor=$(( (root_dev & 255) | ((root_dev >> 12) & 4294967040) ))
	dev_a=$(cat "$SYS_BLOCK_DIR/mmcblk0p5/dev") || die "missing root A device"
	dev_b=$(cat "$SYS_BLOCK_DIR/mmcblk0p6/dev") || die "missing root B device"
	[ "$dev_a" != "$dev_b" ] || die "ambiguous root devices"
	case "$CURRENT:$major:$minor" in
		"A:$dev_a"|"B:$dev_b") ;;
		*) die "running root device disagrees with slot" ;;
	esac
}
