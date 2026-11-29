#!/bin/bash
set -euo pipefail

BOARD_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
STAGE_DIR="$(mktemp -d "${BINARIES_DIR}/cardputerzero-stage.XXXXXX")"
GENIMAGE_TMP="$(mktemp -d "${BINARIES_DIR}/genimage.XXXXXX")"
ROOTPATH_TMP="$(mktemp -d "${BINARIES_DIR}/genimage-root.XXXXXX")"
trap 'rm -rf "$STAGE_DIR" "$GENIMAGE_TMP" "$ROOTPATH_TMP"' EXIT

BOOTSEL_DIR="${STAGE_DIR}/bootsel"
BOOT_DIR="${STAGE_DIR}/boot"
mkdir -p "$BOOTSEL_DIR" "$BOOT_DIR/overlays"
rm -f "${BINARIES_DIR}/msd-update-bundle.tar" \
	"${BINARIES_DIR}/msd-update-bundle.unsigned.tar" \
	"${BINARIES_DIR}/msd-update.raucb"

gzip -9n -c "${BINARIES_DIR}/Image" > "${STAGE_DIR}/kernel-gzip-9.img"
pigz -11 -n -c "${BINARIES_DIR}/Image" > "${BINARIES_DIR}/kernel8.img"
gunzip -c "${BINARIES_DIR}/kernel8.img" | cmp - "${BINARIES_DIR}/Image"
image_bytes="$(wc -c < "${BINARIES_DIR}/Image" | tr -d '[:space:]')"
gzip_bytes="$(wc -c < "${STAGE_DIR}/kernel-gzip-9.img" | tr -d '[:space:]')"
pigz_bytes="$(wc -c < "${BINARIES_DIR}/kernel8.img" | tr -d '[:space:]')"
printf 'Kernel compression sizes (bytes): Image=%s gzip -9n=%s pigz -11=%s\n' \
	"$image_bytes" "$gzip_bytes" "$pigz_bytes"

cp "${BOARD_DIR}/autoboot.txt" "$BOOTSEL_DIR/"
cp "${BINARIES_DIR}/rpi-firmware/bootcode.bin" "$BOOTSEL_DIR/"

cp "${BINARIES_DIR}/rpi-firmware/start_cd.elf" \
	"${BINARIES_DIR}/rpi-firmware/fixup_cd.dat" \
	"${BINARIES_DIR}/rpi-firmware/config.txt" "$BOOT_DIR/"
cp "${BINARIES_DIR}/kernel8.img" \
	"${BINARIES_DIR}/bcm2710-rpi-cm0.dtb" \
	"${BINARIES_DIR}/bcm2710-rpi-3-b.dtb" "$BOOT_DIR/"
cp "${BOARD_DIR}/cmdline_rootfs_a.txt" "${BOARD_DIR}/cmdline_rootfs_b.txt" "$BOOT_DIR/"
cp -a "${BINARIES_DIR}/rpi-firmware/overlays/." "$BOOT_DIR/overlays/"
if [ -d "${BINARIES_DIR}/overlays" ]; then
	cp -a "${BINARIES_DIR}/overlays/." "$BOOT_DIR/overlays/"
fi
"${BOARD_DIR}/tools/check-dt-overlays.sh" \
	"${HOST_DIR:?}" "$BINARIES_DIR" "${BINARIES_DIR}/rpi-firmware/config.txt"
cp "${BINARIES_DIR}/rootfs.squashfs" "$STAGE_DIR/"
python3 "${BOARD_DIR}/data-image.py" prepare "$STAGE_DIR"

genimage \
	--rootpath "${ROOTPATH_TMP}" \
	--tmppath "${GENIMAGE_TMP}" \
	--inputpath "${STAGE_DIR}" \
	--outputpath "${BINARIES_DIR}" \
	--config "${STAGE_DIR}/genimage.cfg"

"${BOARD_DIR}/check-image-layout.sh" "${BINARIES_DIR}/sdcard.img"

python3 "${BOARD_DIR}/tools/rauc-pki.py" --openssl "${HOST_DIR}/bin/openssl" bundle \
	--base "${BASE_DIR}" --target "${TARGET_DIR}" --images "${BINARIES_DIR}" \
	--rauc "${HOST_DIR}/bin/rauc"
