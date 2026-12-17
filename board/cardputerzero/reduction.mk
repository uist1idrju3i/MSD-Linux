BTRFS_PROGS_CONF_OPTS := $(filter-out --enable-convert --with-convert=%,$(BTRFS_PROGS_CONF_OPTS)) --disable-convert
CRYPTSETUP_CONF_OPTS += --disable-external-tokens --disable-luks2-reencryption
LIBOPENSSL_TARGET_ARCH += no-legacy

ifneq ($(BR2_MSD_DEVELOPMENT_IMAGE),y)
LIBV4L_CONF_OPTS += -Dv4l-plugins=false -Dv4l-wrappers=false
endif
