#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
include=${MSD_TEST_CRYPTSETUP_INCLUDE:-/usr/include}
case ${MSD_TEST_REQUIRE_CRYPTSETUP:-0} in
	0) ;;
	1)
		if [ ! -f "$include/libcryptsetup.h" ]; then
			printf '%s\n' 'FAIL: real libcryptsetup test is required but development header is missing' >&2
			exit 1
		fi
		;;
	*) printf '%s\n' 'Invalid MSD_TEST_REQUIRE_CRYPTSETUP (expected 0 or 1)' >&2; exit 2 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
src="$root/package/msd-data-unlock"
cc=${CC:-cc}
"$cc" -std=c11 -Wall -Wextra -Werror -I"$src" \
	"$src/unlock.c" "$root/tests/msd-data-unlock/core.c" -o "$work/core"
"$work/core"
# shellcheck source=/dev/null
. "$root/board/cardputerzero/data-layout.conf"
"$cc" -std=c11 -Wall -Wextra -Werror -I"$src" \
	-DMSD_DATA_INITIAL_BYTES="${MSD_DATA_INITIAL_BYTES}ULL" \
	"$src/boot.c" "$root/tests/msd-data-unlock/boot-core.c" \
	-Wl,--wrap=stat -o "$work/boot-core"
"$work/boot-core"
"$cc" -std=c11 -Wall -Wextra -Werror -I"$src" -Dmain=msd_helper_main \
	-c "$src/main.c" -o "$work/main.o"
"$cc" -std=c11 -Wall -Wextra -Werror -I"$src" "$work/main.o" \
	"$root/tests/msd-data-unlock/main-driver.c" -Wl,--wrap=open -o "$work/main-driver"
"$work/main-driver"
"$cc" -std=c11 -Wall -Wextra -Werror -pthread -I"$src" \
	"$src/unlock.c" "$src/terminal.c" "$root/tests/msd-data-unlock/terminal-driver.c" \
	-o "$work/terminal-driver"
python3 "$root/tests/msd-data-unlock/terminal.py" "$work/terminal-driver"
"$cc" -std=c11 -Wall -Wextra -Werror -pthread -I"$src" \
	"$src/unlock.c" "$root/tests/msd-data-unlock/terminal-write.c" \
	-Wl,--wrap=write,--wrap=poll,--wrap=clock_gettime -o "$work/terminal-write"
"$work/terminal-write"
python3 "$root/tests/msd-data-unlock/requirements.py"
python3 "$root/tests/msd-data-unlock/auth-state.py"
python3 "$root/tests/msd-data-unlock/auth-runtime.py"
python3 "$root/tests/msd-data-unlock/auth-policy.py"
if [ -f "$include/libcryptsetup.h" ]; then
	"$cc" -std=c11 -Wall -Wextra -Werror -pthread -ffunction-sections -fdata-sections \
		-I"$src" -I"$include" "$root/tests/msd-data-unlock/command-driver.c" \
		-Wl,--gc-sections,--wrap=open,--wrap=execv -lutil -o "$work/command-driver"
	for scenario in output empty open-fail child-fail legacy-negative; do
		"$work/command-driver" "$scenario"
	done
	"$cc" -std=c11 -Wall -Wextra -Werror -pthread -I"$src" -I"$include" \
		-Dmain=msd_boot_main -c "$src/boot-main.c" -o "$work/boot-main.o"
	"$cc" -std=c11 -Wall -Wextra -Werror -pthread -I"$src" -I"$include" \
		-DMSD_DATA_INITIAL_BYTES="${MSD_DATA_INITIAL_BYTES}ULL" \
		"$work/boot-main.o" "$src/boot.c" "$src/terminal.c" "$src/unlock.c" \
		"$root/tests/msd-data-unlock/boot-driver.c" \
		-Wl,--wrap=open,--wrap=crypt_init,--wrap=crypt_load,--wrap=crypt_get_label \
		-Wl,--wrap=crypt_set_log_callback,--wrap=crypt_free,--wrap=stat,--wrap=fopen \
		-Wl,--wrap=access,--wrap=execv,--wrap=execl,--wrap=tcsetattr -lcryptsetup -lutil -o "$work/boot-driver"
	for scenario in empty pending ready unknown probe-error tty-missing unlock-fail \
		helper-eof helper-bad grow-fail mkfs-fail mount-fail mkdir-fail version-fail sync-fail post-synced-fail \
		ready-restore-fail prepare-restore-fail; do
		"$work/boot-driver" "$scenario"
	done
	"$cc" -std=c11 -Wall -Wextra -Werror -I"$src" -I"$include" \
		"$src/unlock.c" "$src/crypt-backend.c" "$root/tests/msd-data-unlock/real.c" \
		-Wl,--wrap=fsync -Wl,-l:libcryptsetup.so.12 -o "$work/real"
	"$cc" -std=c11 -Wall -Wextra -Werror -pthread -I"$src" -I"$include" \
		"$src/main.c" "$src/unlock.c" "$src/terminal.c" "$src/crypt-backend.c" \
		-Wl,-l:libcryptsetup.so.12 -o "$work/helper"
	python3 - "$work/helper" <<'PY'
import resource
import subprocess
import sys
helper = sys.argv[1]
for arguments in ([], ["unlock"], ["unlock", "--device", "/missing", "--io", "auto"],
                  ["unlock", "--device", "/missing", "--io", "qemu", "--pin", "not-accepted"],
                  ["prepare", "--device", "/missing", "--io", "qemu", "--control-fd", "0"]):
    p = subprocess.run([helper, *arguments], capture_output=True, timeout=5)
    assert p.returncode == 2 and not p.stdout and b"not-accepted" not in p.stderr
def no_lock():
    resource.setrlimit(resource.RLIMIT_MEMLOCK, (0, 0))
p = subprocess.run([helper, "unlock", "--device", "/missing", "--io", "qemu"],
                   capture_output=True, timeout=5, preexec_fn=no_lock)
assert p.returncode == 1 and not p.stdout and p.stderr == b"msd-data-unlock: stopped\n"
print("ok - CLI: fixed mode, no PIN option, control socket validation, mlock fail-closed")
PY
	truncate -s 64M "$work/header.img"
	"$work/real" "$work/header.img" > "$work/real.log" 2>&1 || {
		printf '%s\n' 'FAIL: real libcryptsetup header test (output withheld to avoid leaking secrets)'
		exit 1
	}
	python3 - "$work/real.log" <<'PY'
from pathlib import Path
import sys
data = Path(sys.argv[1]).read_bytes()
for secret in (b"  original PIN 93!  ", b"replacement PIN 94!", b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"):
    assert secret not in data, "secret leaked from real backend"
print(data.decode(), end="")
PY
else
	printf '%s\n' 'SKIP: optional real libcryptsetup test (development header not installed)'
fi
printf '%s\n' 'All msd-data-unlock tests passed.'
