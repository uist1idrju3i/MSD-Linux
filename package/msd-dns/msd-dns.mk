MSD_DNS_VERSION = 1
MSD_DNS_SITE = $(BR2_EXTERNAL_MSD_PATH)/package/msd-dns
MSD_DNS_SITE_METHOD = local
MSD_DNS_LICENSE = GPL-2.0-only
MSD_DNS_LICENSE_FILES = COPYING
MSD_DNS_DEPENDENCIES = unbound msd-time

define MSD_DNS_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-dns-launch $(@D)/launch.c -lssl -lcrypto
	$(TARGET_CC) $(TARGET_CFLAGS) -fstack-clash-protection --param=stack-clash-protection-guard-size=12 \
		-Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-dns-anchor $(@D)/anchor.c -lcrypto
endef

define MSD_DNS_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/msd-dns-launch $(TARGET_DIR)/usr/libexec/msd/msd-dns-launch
	$(INSTALL) -D -m 0755 $(@D)/msd-dns-anchor $(TARGET_DIR)/usr/libexec/msd/msd-dns-anchor
	rm -f $(TARGET_DIR)/etc/init.d/S70unbound $(TARGET_DIR)/usr/sbin/unbound-control $(TARGET_DIR)/usr/sbin/unbound-control-setup $(TARGET_DIR)/usr/sbin/unbound-anchor $(TARGET_DIR)/usr/sbin/unbound-host $(TARGET_DIR)/usr/bin/unbound-host
endef

$(eval $(generic-package))
