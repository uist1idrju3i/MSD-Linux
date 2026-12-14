#!/bin/sh
set -eu
umask 077
printf 'HWSIM_START=1\n'
mkdir /run/hwsim /run/hwsim-input /run/hwsim-control
chmod 0711 /run/hwsim-control
mount -t tmpfs -o mode=0700,size=32m,exec tmpfs /run/hwsim
modprobe usb_storage
i=0
while ! test -b /dev/sda; do
    test "$i" -lt 30
    sleep 1
    i=$((i+1))
done
mount -t vfat -o ro /dev/sda /run/hwsim-input
cp /run/hwsim-input/hostapd /run/hwsim-input/helper /run/hwsim/
chmod 700 /run/hwsim/hostapd /run/hwsim/helper
umount /run/hwsim-input
# CHECK_INPUTS
/run/hwsim/hostapd -v > /run/hwsim/version.log 2>&1 || test "$?" -eq 1
grep -qx 'hostapd v2.12' /run/hwsim/version.log
cat /run/hwsim/version.log
uname -a
/etc/init.d/S45msd-network stop
modprobe mac80211_hwsim radios=2
test -d /sys/class/net/wlan0
test -d /sys/class/net/wlan1
printf 'HWSIM_RADIOS=2\n'
ap_pid=
cleanup() {
    status=$?
    trap - EXIT
    /etc/init.d/S45msd-network stop || true
    if test -n "$ap_pid"; then kill "$ap_pid" 2>/dev/null || true; wait "$ap_pid" || true; fi
    for log in /run/hwsim/*.log /run/msd-network/wifi.log; do
        test ! -f "$log" || { printf '\nLOG=%s\n' "$log"; cat "$log"; }
    done
    dmesg | tail -n 80
    printf 'HWSIM_GUEST_EXIT=%s\n' "$status"
    exit "$status"
}
trap cleanup EXIT
for mode in wpa2 sae nonpmf wrong; do
    pmf=2
    key=WPA-PSK
    test "$mode" != sae || key=SAE
    test "$mode" != nonpmf || pmf=0
    mkdir -p /run/hwsim/ap
    printf '%s\n' 'interface=wlan1' 'driver=nl80211' 'ssid=hwsim-fixture' \
        'hw_mode=g' 'channel=1' 'wpa=2' "wpa_key_mgmt=$key" \
        'rsn_pairwise=CCMP' "ieee80211w=$pmf" \
        'wpa_passphrase=fixture-only-4578' 'ctrl_interface=/run/hwsim/ap' > /run/hwsim/ap.conf
    /run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf > "/run/hwsim/ap-$mode.log" 2>&1 &
    ap_pid=$!
    i=0
    while ! grep -q 'AP-ENABLED' "/run/hwsim/ap-$mode.log"; do
        test "$i" -lt 30
        kill -0 "$ap_pid"
        sleep 1
        i=$((i+1))
    done
    test ! -e /sys/class/net/wlan1
    printf 'HWSIM_AP_ISOLATED case=%s\n' "$mode"
    /etc/init.d/S45msd-network start
    start-stop-daemon -K -q -x /sbin/dhcpcd || true
    i=0
    while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
        test "$i" -lt 30
        sleep 1
        i=$((i+1))
    done
    pid=$(cat /run/msd-network/wifi.pid)
    awk '/^(Name|Uid|Gid|CapEff|CapBnd|NoNewPrivs|Seccomp):/' "/proc/$pid/status"
    awk '/^Uid:|^Gid:/ {if($2!=202 || $3!=202 || $4!=202 || $5!=202) exit 1; n++}
         /^CapEff:/ {if($2!="0000000000003000") exit 1; n++}
         /^Seccomp:/ {if($2!=2) exit 1; n++}
         END {if(n!=4) exit 1}' "/proc/$pid/status"
    printf 'HWSIM_PRODUCT_IDENTITY case=%s\n' "$mode"
    /run/hwsim/helper test "$mode"
    /etc/init.d/S45msd-network stop
    kill "$ap_pid"
    wait "$ap_pid" || true
    ap_pid=
done
printf 'HWSIM_ALL_PASS=1\n'
