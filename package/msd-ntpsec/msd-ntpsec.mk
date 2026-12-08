MSD_NTPSEC_VERSION = $(NTPSEC_VERSION)
MSD_NTPSEC_SOURCE = $(NTPSEC_SOURCE)
MSD_NTPSEC_SITE = $(NTPSEC_SITE)
MSD_NTPSEC_LICENSE = $(NTPSEC_LICENSE)
MSD_NTPSEC_LICENSE_FILES = $(NTPSEC_LICENSE_FILES)
MSD_NTPSEC_CPE_ID_VENDOR = ntpsec
MSD_NTPSEC_CPE_ID_PRODUCT = ntpsec
MSD_NTPSEC_DEPENDENCIES = host-bison host-pkgconf libcap libseccomp openssl

define MSD_NTPSEC_COPY_TIME_STATE_HEADER
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_MSD_PATH)/package/msd-time/msd_time_state.h $(@D)/include/msd_time_state.h
endef
MSD_NTPSEC_POST_PATCH_HOOKS += MSD_NTPSEC_COPY_TIME_STATE_HEADER

MSD_NTPSEC_CONF_ENV = CC="$(HOSTCC)" CFLAGS="$(HOST_CFLAGS)"
MSD_NTPSEC_CONF_OPTS = \
	--cross-compiler="$(TARGET_CC)" \
	--cross-cflags="$(TARGET_CFLAGS) -std=gnu99" \
	--cross-ldflags="$(TARGET_LDFLAGS)" \
	--notests \
	--enable-early-droproot \
	--enable-seccomp \
	--disable-debug-gdb \
	--disable-mdns-registration \
	--enable-pylib=none \
	--nopyc --nopyo --nopycache \
	--disable-doc --disable-manpage

define MSD_NTPSEC_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/build/main/ntpd/ntpd $(TARGET_DIR)/usr/sbin/ntpd
endef

$(eval $(waf-package))
