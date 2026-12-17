MSD_NETWORK_VERSION = 1
MSD_NETWORK_SITE = $(BR2_EXTERNAL_MSD_PATH)/package/msd-network
MSD_NETWORK_SITE_METHOD = local
MSD_NETWORK_LICENSE = GPL-2.0-only
MSD_NETWORK_LICENSE_FILES = COPYING
MSD_NETWORK_DEPENDENCIES = wpa_supplicant dhcpcd openssl nftables

ifeq ($(BR2_PACKAGE_MSD_NETWORK),y)
MSD_NETWORK_WPA_DISABLED = CONFIG_DPP CONFIG_DPP2 CONFIG_SAE_PK CONFIG_OWE CONFIG_SUITEB CONFIG_SUITEB192 CONFIG_TDLS CONFIG_DEBUG_FILE CONFIG_DEBUG_SYSLOG CONFIG_IEEE80211R CONFIG_CTRL_IFACE_DBUS_INTRO
WPA_SUPPLICANT_CONFIG_ENABLE := $(filter-out $(MSD_NETWORK_WPA_DISABLED),$(WPA_SUPPLICANT_CONFIG_ENABLE))
WPA_SUPPLICANT_CONFIG_DISABLE += $(MSD_NETWORK_WPA_DISABLED)
WPA_SUPPLICANT_CONFIG_ENABLE += CONFIG_NO_TKIP
DHCPCD_CONFIG_OPTS += --enable-seccomp --dbdir=/run/msd-network/dhcpcd/db --rundir=/run/msd-network/dhcpcd --statedir=/run/msd-network/dhcpcd
endif

define MSD_NETWORK_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-firewall $(@D)/firewall.c -lnftables
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-firewall-monitor $(@D)/monitor.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-network-launch $(@D)/launch.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-network-resolv $(@D)/resolv.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-wifi $(@D)/wifi.c -lcrypto
endef

define MSD_NETWORK_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/msd-firewall $(TARGET_DIR)/usr/libexec/msd/msd-firewall
	rm -f $(TARGET_DIR)/usr/libexec/msd/firewall-policy.awk
	$(INSTALL) -D -m 0755 $(@D)/msd-firewall-monitor $(TARGET_DIR)/usr/libexec/msd/msd-firewall-monitor
	$(INSTALL) -D -m 0755 $(@D)/msd-network-launch $(TARGET_DIR)/usr/libexec/msd/msd-network-launch
	$(INSTALL) -D -m 0755 $(@D)/msd-network-resolv $(TARGET_DIR)/usr/libexec/msd/msd-network-resolv
	$(INSTALL) -D -m 0755 $(@D)/msd-wifi $(TARGET_DIR)/usr/sbin/msd-wifi
	rm -f $(TARGET_DIR)/etc/init.d/S41dhcpcd $(TARGET_DIR)/etc/init.d/*wpa_supplicant* $(TARGET_DIR)/etc/network/if-up.d/wpasupplicant $(TARGET_DIR)/etc/network/if-down.d/wpasupplicant $(TARGET_DIR)/etc/wpa_supplicant.conf $(TARGET_DIR)/etc/dhcpcd.conf
endef

$(eval $(generic-package))
