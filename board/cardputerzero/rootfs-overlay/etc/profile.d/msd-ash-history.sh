#!/bin/ash
# shellcheck shell=dash

export HISTFILE=""

msd_history_profile() {
	local uid directory
	# shellcheck source=board/cardputerzero/rootfs-overlay/usr/libexec/msd/ash-history.sh
	. /usr/libexec/msd/ash-history.sh
	msd_history_ram || return
	msd_history_directory /run/msd-ash-history 0 755 || return
	uid=$(id -u) || return
	case "$uid" in
		''|*[!0-9]*) return ;;
	esac
	directory=/run/msd-ash-history/$uid
	(umask 077; mkdir -m 0700 "$directory") 2>/dev/null || :
	msd_history_directory "$directory" "$uid" 700 || return
	[ ! -L "$directory/history" ] || return
	if [ -e "$directory/history" ]; then
		[ -f "$directory/history" ] &&
			[ "$(stat -c '%u:%a' "$directory/history" 2>/dev/null)" = "$uid:600" ] || return
	fi
	export HISTFILE="$directory/history"
}

msd_history_profile
unset -f msd_history_profile msd_history_directory msd_history_ram
