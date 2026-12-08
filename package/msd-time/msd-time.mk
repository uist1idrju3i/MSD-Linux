MSD_TIME_VERSION = 1
MSD_TIME_SITE = $(BR2_EXTERNAL_MSD_PATH)/package/msd-time
MSD_TIME_SITE_METHOD = local
MSD_TIME_LICENSE = GPL-2.0-only
MSD_TIME_LICENSE_FILES = COPYING
MSD_TIME_DEPENDENCIES = msd-ntpsec

define MSD_TIME_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-time-launch $(@D)/launch.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror $(TARGET_LDFLAGS) -o $(@D)/msd-time-state $(@D)/state.c
endef

define MSD_TIME_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/msd-time-launch $(TARGET_DIR)/usr/libexec/msd/msd-time-launch
	$(INSTALL) -D -m 0755 $(@D)/msd-time-state $(TARGET_DIR)/usr/libexec/msd/msd-time-state
endef

$(eval $(generic-package))
