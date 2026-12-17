#!/bin/sh

msd_history_directory() {
	[ ! -L "$1" ] && [ -d "$1" ] &&
		[ "$(stat -c '%u:%a' "$1" 2>/dev/null)" = "$2:$3" ]
}

msd_history_ram() {
	msd_history_directory /run 0 755 || return 1
	awk '
		$2 == "/run" { mounts++; ram = ($3 == "tmpfs") }
		$2 == "/run/msd-ash-history" || index($2, "/run/msd-ash-history/") == 1 { unsafe = 1 }
		END { exit !(mounts == 1 && ram && !unsafe) }
	' /proc/mounts
}
