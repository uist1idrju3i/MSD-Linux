#!/bin/sh
set -eu
wait_status() {
    count=0
    while :; do
        msd-wifi status > /run/hwsim/wired-status
        if grep -q "$1" /run/hwsim/wired-status; then break; fi
        count=$((count+1))
        test "$count" -lt 90
        sleep 1
    done
    cat /run/hwsim/wired-status
}
block_writes() {
    for file in /sys/class/block/mmcblk0*/stat; do
        printf '%s ' "$file"
        awk '{print $7}' "$file"
    done
}
case "$1" in
    setup)
        modprobe cdc_ether
        /run/hwsim/helper config wpa2
        /run/hwsim/helper ap /run/hwsim/hostapd /run/hwsim/ap.conf dhcp > /run/hwsim/wired-ap.log 2>&1 &
        echo "$!" > /run/hwsim/ap.pid
        count=0
        while ! grep -q AP-ENABLED /run/hwsim/wired-ap.log; do
            count=$((count+1)); test "$count" -lt 30; sleep 1
        done
        /etc/init.d/S45msd-network start
        count=0
        while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
            count=$((count+1)); test "$count" -lt 30; sleep 1
        done
        /run/hwsim/helper manage wpa2
        cat /run/msd-network/dhcp.pid > /run/hwsim/dhcp-before
        printf 'WIRED_SETUP=PASS\n'
        ;;
    up)
        wait_status 'Wi-Fi standby:'
        test ! -e /run/msd-network/wifi.pid
        cmp /run/hwsim/dhcp-before /run/msd-network/dhcp.pid
        ip -4 addr show usb0 | grep 'inet 10.0.2.'
        ip -4 route show dev usb0 | tee /run/hwsim/wired-routes
        grep '^10.0.2.0/24 .*metric 100' /run/hwsim/wired-routes
        test -z "$(ip -4 addr show wlan0 | grep 'inet ' || true)"
        test -z "$(ip -6 addr show wlan0 | grep 'inet6 ' || true)"
        /usr/libexec/msd/msd-firewall check
        test "$(msd-wifi retry > /run/hwsim/rejected 2>&1; echo $?)" != 0
        grep 'Wired priority /' /run/hwsim/rejected
        cat /run/msd-network/monitor.log
        printf 'WIRED_UP=PASS\n'
        ;;
    usb-off)
        device=$(readlink -f /sys/class/net/usb0/device)
        while ! test -f "$device/idVendor"; do
            test "$device" != /
            device=${device%/*}
        done
        printf '%s\n' "$device" > /run/hwsim/wired-usb-device
        if test -w "$device/authorized" &&
           printf '0\n' > "$device/authorized"; then
            method=authorized
        else
            printf '%s\n' "${device##*/}" > /sys/bus/usb/drivers/usb/unbind
            method=usb-driver-unbind
        fi
        printf '%s\n' "$method" > /run/hwsim/wired-usb-method
        count=0
        while test -e /sys/class/net/usb0; do
            count=$((count+1)); test "$count" -lt 15; sleep 1
        done
        printf 'WIRED_USB_METHOD=%s\nWIRED_USB_REMOVED=PASS\n' "$method"
        ;;
    usb-on)
        device=$(cat /run/hwsim/wired-usb-device)
        case "$(cat /run/hwsim/wired-usb-method)" in
            authorized) printf '1\n' > "$device/authorized" ;;
            usb-driver-unbind) printf '%s\n' "${device##*/}" > /sys/bus/usb/drivers/usb/bind ;;
            *) exit 1 ;;
        esac
        count=0
        while ! test -e /sys/class/net/usb0; do
            count=$((count+1)); test "$count" -lt 15; sleep 1
        done
        printf 'WIRED_USB_RETURNED=PASS\n'
        ;;
    restored)
        wait_status '^Ready /'
        test -s /run/msd-network/wifi.pid
        cmp /run/hwsim/dhcp-before /run/msd-network/dhcp.pid
        ip -4 addr show wlan0 | grep 'inet 10.77.0.'
        /usr/libexec/msd/msd-firewall check
        printf 'WIRED_RESTORED=PASS\n'
        ;;
    disconnect)
        msd-wifi disconnect
        printf 'WIRED_DISCONNECT=PASS\n'
        ;;
    offline)
        wait_status '^Offline /'
        sleep 8
        msd-wifi status | grep '^Offline /'
        test -s /run/msd-network/wifi.pid
        printf 'WIRED_MANUAL_OFFLINE=PASS\n'
        ;;
    connect)
        /run/hwsim/helper manage wpa2
        ;;
    break)
        printf '#!/bin/sh\nprintf "recovery-check\\n" >> /run/hwsim/recovery-check.log\nexit 1\n' > /run/hwsim/failed-check
        chmod 700 /run/hwsim/failed-check
        mount --bind /run/hwsim/failed-check /usr/libexec/msd/msd-firewall
        ;;
    kill)
        kill -KILL "$(cat /run/msd-network/monitor.pid)"
        ;;
    closed)
        count=0
        while start-stop-daemon -K -t -q -x /sbin/dhcpcd ||
              start-stop-daemon -K -t -q -x /usr/sbin/wpa_supplicant; do
            count=$((count+1)); test "$count" -lt 10; sleep 1
        done
        if test -f /run/hwsim/failed-check; then
            grep recovery-check /run/hwsim/recovery-check.log
        fi
        printf 'WIRED_FAIL_CLOSED=PASS\n'
        ;;
    restart)
        umount /usr/libexec/msd/msd-firewall
        rm /run/hwsim/failed-check
        nft -f /etc/nftables.conf
        /etc/init.d/S45msd-network restart
        count=0
        while ! test -S /run/msd-network/wifi/ctrl/wlan0; do
            count=$((count+1)); test "$count" -lt 30; sleep 1
        done
        /run/hwsim/helper manage wpa2
        cat /run/msd-network/dhcp.pid > /run/hwsim/dhcp-before
        ;;
    final)
        /run/hwsim/helper audit
        /etc/init.d/S45msd-network stop
        kill "$(cat /run/hwsim/ap.pid)"
        block_writes > /run/hwsim/block-after
        cat /run/hwsim/block-before /run/hwsim/block-after
        cmp /run/hwsim/block-before /run/hwsim/block-after
        printf 'HWSIM_PRODUCT_WRITES=0\nWIRED_ACCEPTANCE=PASS\n'
        ;;
    diagnostics)
        /run/hwsim/helper audit
        cat /run/msd-network/monitor.log /run/msd-network/wifi.log /run/msd-network/dhcpcd.log
        ls -l /run/msd-network/wifi/ctrl
        ;;
    *) exit 1 ;;
esac
