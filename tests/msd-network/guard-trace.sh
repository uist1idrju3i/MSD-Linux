#!/bin/sh
case "$1" in
    wpa2) reason=abnormal ;;
    sae) reason=stop ;;
    *) return 0 ;;
esac
upstream=$(cat /run/msd-network/wifi.pid)
guard=$(awk '/^PPid:/{print $2}' "/proc/$upstream/status")
test "$guard" -gt 1
test "$(readlink "/proc/$guard/exe")" = "/usr/libexec/msd/msd-network-launch"
test "$(tr '\000' ' ' < "/proc/$guard/cmdline")" = "msd-network-launch wifi "
trace="/run/hwsim/guard-$reason.trace"
/run/hwsim/strace -qq -s 0 -p "$guard" -o "$trace" &
tracer=$!
attempts=0
while ! grep -Eq "^TracerPid:[[:space:]]+$tracer$" "/proc/$guard/status"; do
    kill -0 "$tracer"
    test "$attempts" -lt 15
    attempts=$((attempts+1))
    sleep 1
done
if test "$reason" = abnormal; then
    kill -KILL "$upstream"
else
    /etc/init.d/S45msd-network stop
fi
attempts=0
while test -e "/proc/$guard" || test -e "/proc/$upstream"; do
    test "$attempts" -lt 15
    attempts=$((attempts+1))
    sleep 1
done
wait "$tracer"
printf 'GUARD_TRACE_BEGIN=%s\n' "$reason"
cat "$trace"
printf 'GUARD_TRACE_END=%s\nGUARD_EXIT=%s:PASS\n' "$reason" "$reason"
