BTRFS_PROGS_CONF_OPTS := $(filter-out --enable-convert --with-convert=%,$(BTRFS_PROGS_CONF_OPTS)) --disable-convert
CRYPTSETUP_CONF_OPTS += --disable-external-tokens --disable-luks2-reencryption
LIBOPENSSL_TARGET_ARCH += no-legacy
