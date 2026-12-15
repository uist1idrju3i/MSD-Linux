#!/bin/sh
printf 'RESTORE_DIAGNOSTIC=FAILURE\n'
date -u
for path in /run/msd-network/admin /run/msd-network/admin/control /run/msd-network/admin/lock; do
    stat -c '%F %u:%g %a %n' "$path" || :
done
grep '/run/msd-network/admin/control' /proc/net/unix || :
found=no
for directory in /proc/[0-9]*; do
    test -r "$directory/comm" || continue
    read -r name < "$directory/comm" || continue
    test "$name" = msd-wifi || continue
    found=yes
    printf 'MANAGER_PID=%s\n' "${directory##*/}"
    if kill -0 "${directory##*/}" 2>/dev/null; then
        printf 'MANAGER_ALIVE=yes\n'
    else
        printf 'MANAGER_ALIVE=no\n'
    fi
    sed -n '/^Name:/p;/^State:/p;/^Pid:/p;/^PPid:/p;/^Uid:/p;/^Gid:/p' "$directory/status"
done
printf 'MANAGER_FOUND=%s\n' "$found"
