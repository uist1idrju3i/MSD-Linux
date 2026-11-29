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
	root_dev=${MSD_RAUC_ROOT_DEV:-$(stat -c '%d' "$ROOT_PATH")}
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
