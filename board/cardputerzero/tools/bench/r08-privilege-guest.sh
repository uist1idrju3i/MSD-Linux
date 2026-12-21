#!/bin/sh
set -eu
export LC_ALL=C

starttime() {
    IFS= read -r line < "$1/stat" || return 1
    rest=${line##*) }
    # shellcheck disable=SC2086
    set -- $rest
    test "$#" -ge 20 || return 1
    printf '%s\n' "${20}"
}

printf 'R08_BEGIN\n'
awk '{print "R08_UPTIME\t" $1}' /proc/uptime
for lsm in /sys/kernel/security/lsm /proc/sys/kernel/yama/ptrace_scope; do
    if test -r "$lsm"; then
        awk -v path="$lsm" '{print "R08_LSM\t" path "\t" $0}' "$lsm"
    fi
done
for path in /data /run /etc /dev /var/log; do
    stat -c 'R08_PATH %a %u %g %n' "$path"
    stat -L -c 'R08_PATH_TARGET %a %u %g %n' "$path"
done

nets=/run/r08-netns
: > "$nets"
for proc in /proc/[0-9]*; do
    pid=${proc##*/}
    if ! before=$(starttime "$proc" 2>/dev/null); then
        printf 'R08_GAP\t%s\tbefore\n' "$pid"
        continue
    fi
    exe=$(readlink "$proc/exe" 2>/dev/null) || {
        if ! grep -q '^Kthread:[[:space:]]*1$' "$proc/status" 2>/dev/null; then
            printf 'R08_GAP\t%s\texe\n' "$pid"
        fi
        continue
    }
    printf 'R08_PROCESS\t%s\t%s\t%s\n' "$pid" "$before" "$exe"
    awk -v pid="$pid" '/^(Name|PPid|Uid|Gid|Groups|Cap(Inh|Prm|Eff|Bnd|Amb)|NoNewPrivs|Seccomp(_filters)?):/ {
        print "R08_STATUS\t" pid "\t" $0
    }' "$proc/status" 2>/dev/null || :
    for link in "$proc"/ns/* "$proc"/fd/* "$proc"/root "$proc"/cwd; do
        if value=$(readlink "$link" 2>/dev/null); then
            key=${link#"$proc"/}
            printf 'R08_LINK\t%s\t%s\t%s\n' "$pid" "$key" "$value"
            case "$key" in
                fd/*)
                    awk -v pid="$pid" -v fd="${key#fd/}" '/^flags:/ {
                        print "R08_FDFLAGS\t" pid "\t" fd "\t" $2
                    }' "$proc/fdinfo/${key#fd/}" 2>/dev/null || :
                    ;;
            esac
        fi
    done
    awk -v pid="$pid" '{print "R08_CGROUP\t" pid "\t" $0}
        END {if (NR == 0) print "R08_CGROUP\t" pid "\t"}' "$proc/cgroup" 2>/dev/null || :
    mnt=$(readlink "$proc/ns/mnt" 2>/dev/null) || mnt=unknown
    awk -v pid="$pid" -v mnt="$mnt" '{print "R08_MOUNT\t" pid "\t" mnt "\t" $0}' \
        "$proc/mountinfo" 2>/dev/null || :
    net=$(readlink "$proc/ns/net" 2>/dev/null) || net=unknown
    if test "$net" != unknown && ! grep -Fxq "$net" "$nets"; then
        for family in tcp tcp6 udp udp6 raw raw6 unix netlink packet; do
            test -r "$proc/net/$family" || continue
            awk -v pid="$pid" -v net="$net" -v family="$family" 'NR > 1 {
                prefix = "R08_SOCKET\t" pid "\t" net "\t" family "\t"
                if (family == "unix") print prefix $7, $4, $5, $6, $8
                else if (family == "netlink") print prefix $10, $2, $3, $4
                else if (family == "packet") print prefix $9, $3, $4, $5
                else print prefix $10, $2, $3, $4
            }' \
                "$proc/net/$family" 2>/dev/null || :
        done
        printf '%s\n' "$net" >> "$nets"
    fi
    if after=$(starttime "$proc" 2>/dev/null) && test "$before" = "$after"; then
        printf 'R08_STABLE\t%s\t%s\n' "$pid" "$after"
    else
        printf 'R08_GAP\t%s\tchanged\n' "$pid"
    fi
done
rm -f "$nets"
printf 'R08_END\n'
