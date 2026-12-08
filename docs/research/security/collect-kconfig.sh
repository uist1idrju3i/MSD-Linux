#!/bin/bash
set -euo pipefail
if (( $# != 2 )); then
    echo "usage: collect-kconfig.sh BUILD OUTPUT" >&2
    exit 2
fi
root=$(pwd)
build=$(realpath "$1")
out=$(realpath -m "$2")
mkdir "$out"
kernel="$build/build/linux-custom"
objects="$kernel/scripts/kconfig"
gcc -Wall -Werror -I"$objects" -I"$kernel/scripts/include" \
    docs/research/security/dump-kconfig.c \
    "$objects"/{confdata,expr,lexer.lex,menu,parser.tab,preprocess,symbol,util}.o \
    -o "$out/dump-linux"
gcc -Wall -Werror -DMSD_BUILDROOT -DKBUILD_NO_NLS \
    -Ivendor/buildroot/support/kconfig docs/research/security/dump-kconfig.c \
    "$build/build/buildroot-config/zconf.tab.o" -o "$out/dump-buildroot"
cp "$kernel/.config" "$out/linux.config"
cp "$build/.config" "$out/buildroot.config"
cd "$out"
export ARCH=arm64 SRCARCH=arm64 srctree="$kernel"
export CC="$build/host/bin/aarch64-linux-gcc" LD="$build/host/bin/aarch64-linux-ld"
export NM="$build/host/bin/aarch64-linux-nm" OBJCOPY="$build/host/bin/aarch64-linux-objcopy"
export CC_VERSION_TEXT
CC_VERSION_TEXT=$("$CC" --version | head -n 1)
export KERNELVERSION
KERNELVERSION=$(cat "$kernel/include/config/kernel.release")
export RUSTC=rustc BINDGEN=bindgen RUSTC_BOOTSTRAP=1
"$out/dump-linux" "$kernel/Kconfig" "$out/linux.config" > linux-symbols.csv 2> linux-parser.stderr
export srctree="$root/vendor/buildroot" BR2_EXTERNAL_MSD_PATH="$root" BR2_EXTERNAL_NAMES=MSD
export BR2_EXTERNAL_MSD_VERSION BR2_VERSION=2026.11 BR2_BASE_DIR="$build"
export BASE_DIR="$build" BR2_VERSION_FULL=2026.11 HOSTARCH
HOSTARCH=$(gcc -dumpmachine | cut -d- -f1)
export HOST_GCC_VERSION BR2_DEFCONFIG="$root/configs/msd_cardputerzero_defconfig" SKIP_LEGACY=
HOST_GCC_VERSION=$(gcc -dumpversion | cut -d. -f1)
BR2_EXTERNAL_MSD_VERSION=$(sed -n 's/^BR2_EXTERNAL_MSD_VERSION="\(.*\)"$/\1/p' buildroot.config)
"$out/dump-buildroot" "$srctree/Config.in" "$out/buildroot.config" > buildroot-symbols.csv 2> buildroot-parser.stderr
sha256sum linux.config buildroot.config linux-symbols.csv buildroot-symbols.csv
