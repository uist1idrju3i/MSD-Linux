#!/bin/sh
set -eu
umask 077
d=/run/seccomp-survey
printf '%s  %s\n' "$1" "$d/strace" | sha256sum -c -
"$d/strace" -V | head -n 1
"$d/strace" -qq -e trace=exit_group -o "$d/control" /bin/true
grep -q '^exit_group(' "$d/control"
printf 'SURVEY_CONTROL=exit_group\n'

capture() {
    phase=$1
    shift
    mkdir "$d/$phase"
    printf 'SURVEY_PHASE %s\n' "$phase"
    for proc in /proc/[0-9]*; do
        exe=$(readlink "$proc/exe" 2>/dev/null) || continue
        name=${exe##*/}
        comm=$(cat "$proc/comm" 2>/dev/null) || continue
        case "$name" in busybox) name=$comm ;; esac
        case "$name" in
            msd-dns-launch|unbound|msd-time-launch|ntpd|msd-network-launch|msd-firewall-monitor|msd-wifi|wpa_supplicant|dhcpcd|rauc|rauc-nbd|syslogd|klogd|watchdog|mdev) ;;
            *) continue ;;
        esac
        pid=${proc##*/}
        if test "$name" = dhcpcd; then
            cmd=$(tr '\000' ' ' < "$proc/cmdline" 2>/dev/null) || continue
            case "$cmd" in
                *'privileged proxy'*) name=dhcpcd-privileged ;;
                *'network proxy'*) name=dhcpcd-network ;;
                *'control proxy'*) name=dhcpcd-control ;;
                *'BPF proxy'*) name=dhcpcd-bpf ;;
                *'manager'*) name=dhcpcd-manager ;;
            esac
        fi
        if test "$name" = msd-network-launch; then
            mode=$(tr '\000' '\n' < "$proc/cmdline" | tail -n 1)
            case "$mode" in wifi|dhcp) name="network-guard-$mode" ;; esac
        fi
        status=$(awk '/^PPid:|^NoNewPrivs:|^Seccomp:|^Seccomp_filters:|^Threads:/ {printf " %s", $2}' "$proc/status" 2>/dev/null) || continue
        printf 'SURVEY_PID %s %s %s%s\n' "$phase" "$pid" "$name" "$status"
        for task in "$proc"/task/*; do
            tid=${task##*/}
            test "$tid" = "$pid" || printf 'SURVEY_THREAD %s %s %s\n' "$phase" "$pid" "$tid"
        done
        set -- "$@" -p "$pid"
    done
    "$d/strace" -ff -I 2 -qq -r -s 0 -e 'raw=!execve,execveat,clone,clone3,fork,vfork' \
        -o "$d/$phase/call" "$@" 2>"$d/$phase/errors" &
    tracer=$!
    sleep 2
    kill -0 "$tracer"
}

collect() {
    kill -TERM "$tracer" 2>/dev/null || :
    wait "$tracer" || :
    if test -s "$d/$phase/errors"; then
        printf 'SURVEY_TRACE_ERRORS %s\n' "$phase"
        cat "$d/$phase/errors"
    fi
    for trace in "$d/$phase"/call.*; do
        test -f "$trace" || continue
        awk -v phase="$phase" -v tid="${trace##*.}" '
            {
                sub(/^[[:space:]]*[0-9]+\.[0-9]+[[:space:]]+/, "")
                if ($0 ~ /runs in .* mode/) print "SURVEY_ABI", phase, tid, "personality-change"
                if ($0 ~ /^[a-zA-Z_][a-zA-Z_0-9]*\(/) {
                    call=$0; sub(/\(.*/, "", call)
                } else if ($0 ~ /^<\.\.\. [a-zA-Z_][a-zA-Z_0-9]* resumed>/) {
                    call=$2
                } else next
                print "SURVEY_CALL", phase, tid, call
                if (call ~ /^(clone3?|fork|vfork)$/ && $0 ~ / = [1-9][0-9]*$/)
                    print "SURVEY_CHILD", phase, tid, $NF
                if (call ~ /^execve(at)?$/ && $0 ~ / = 0$/ && match($0, /"[^"]+"/)) {
                    name=substr($0, RSTART+1, RLENGTH-2)
                    sub(/^.*\//, "", name)
                    if (name ~ /^(msd-firewall|msd-dns-launch|unbound|msd-network-launch|wpa_supplicant|dhcpcd|msd-wifi|msd-time-launch|ntpd|rauc|rauc-nbd)$/)
                        print "SURVEY_EXEC", phase, tid, name
                    else print "SURVEY_EXEC", phase, tid, "other"
                }
            }' "$trace" | sort -u
    done
}

capture normal
modprobe cdc_ether
date -u -s "@$2"
for _ in $(seq 1 45); do
    if ip -4 addr show usb0 2>/dev/null | grep -q 'inet 10.0.2.'; then
        printf 'SURVEY_EVENT normal dhcp4=1\n'
        break
    fi
    sleep 1
done
for _ in $(seq 1 60); do
    if grep -q '^available=1$' /run/msd-dns/status 2>/dev/null; then
        printf 'SURVEY_EVENT normal dot_ready=1\n'
        break
    fi
    sleep 1
done
for name in cloudflare.com example.org; do
    if timeout 10 nslookup "$name" 127.0.0.1 >/dev/null 2>&1; then
        printf 'SURVEY_EVENT normal dns_query=1\n'
    else
        printf 'SURVEY_EVENT normal dns_query=0\n'
    fi
done
test ! -r /run/msd-dns/status || grep '^available=' /run/msd-dns/status
sleep 12
collect

capture reconnect
if ip link set usb0 down; then
    sleep 4
    if ip link set usb0 up; then
        printf 'SURVEY_EVENT reconnect link_cycle=1\n'
        for _ in $(seq 1 40); do
            if ip -4 addr show usb0 2>/dev/null | grep -q 'inet 10.0.2.'; then
                printf 'SURVEY_EVENT reconnect dhcp4=1\n'
                break
            fi
            sleep 1
        done
    fi
fi
sleep 8
collect

capture error
nft flush ruleset
for _ in $(seq 1 12); do
    if test ! -S /run/msd-network/guard/control; then
        printf 'SURVEY_EVENT error firewall_control_removed=1\n'
        break
    fi
    sleep 1
done
sleep 4
collect
/etc/init.d/S35nftables start
/etc/init.d/S45msd-network restart
/etc/init.d/S48msd-dns restart
/etc/init.d/S47msd-time restart
sleep 8

capture stop
for service in S47msd-time S48msd-dns S45msd-network; do
    if "/etc/init.d/$service" stop; then
        printf 'SURVEY_EVENT stop %s=0\n' "$service"
    else
        printf 'SURVEY_EVENT stop %s=1\n' "$service"
    fi
done
collect
printf 'SURVEY_DONE=1\n'
