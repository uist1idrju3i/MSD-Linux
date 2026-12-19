MSD_DATA_UNLOCK_VERSION = 1
MSD_DATA_UNLOCK_SITE = $(BR2_EXTERNAL_MSD_PATH)/package/msd-data-unlock
MSD_DATA_UNLOCK_SITE_METHOD = local
MSD_DATA_UNLOCK_LICENSE = GPL-2.0-only
MSD_DATA_UNLOCK_LICENSE_FILES = COPYING
MSD_DATA_UNLOCK_DEPENDENCIES = cryptsetup libxcrypt

define MSD_DATA_UNLOCK_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -pthread $(TARGET_LDFLAGS) \
		-o $(@D)/msd-auth $(@D)/auth-main.c $(@D)/auth-state.c \
		$(@D)/terminal.c $(@D)/unlock.c -lcrypt
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -pthread $(TARGET_LDFLAGS) \
		-o $(@D)/msd-data-unlock $(@D)/main.c $(@D)/unlock.c \
		$(@D)/terminal.c $(@D)/crypt-backend.c -lcryptsetup
	. "$(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/data-layout.conf" && \
	$(TARGET_CC) $(TARGET_CFLAGS) -fstack-clash-protection --param=stack-clash-protection-guard-size=12 \
		-Wall -Wextra -Werror -pthread $(TARGET_LDFLAGS) \
		-DMSD_DATA_INITIAL_BYTES=$${MSD_DATA_INITIAL_BYTES}ULL \
		-o $(@D)/msd-data-boot $(@D)/boot-main.c $(@D)/boot.c \
		$(@D)/terminal.c $(@D)/unlock.c -lcryptsetup
endef

define MSD_DATA_UNLOCK_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/msd-auth $(TARGET_DIR)/usr/sbin/msd-auth
	$(INSTALL) -D -m 0755 $(@D)/msd-data-unlock $(TARGET_DIR)/usr/sbin/msd-data-unlock
	$(INSTALL) -D -m 0755 $(@D)/msd-data-boot $(TARGET_DIR)/usr/sbin/msd-data-boot
endef

ifeq ($(BR2_MSD_DEVELOPMENT_IMAGE),)
define MSD_DATA_UNLOCK_PERMISSIONS
	/usr/bin/passwd f 4755 0 0 - - - - -
endef
endif

$(eval $(generic-package))
