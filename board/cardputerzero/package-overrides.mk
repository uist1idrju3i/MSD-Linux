override WPA_SUPPLICANT_VERSION = 2.12.2
override WPA_SUPPLICANT_SITE = https://w1.fi/releases

override RPI_FIRMWARE_VERSION = 6f0881cba8bea8ec24956a5718714730e9936ec5
override BRCMFMAC_SDIO_FIRMWARE_RPI_VERSION = d8520a3b00ed1bf6c6bd1ab7dda1cee6cdec99a3

override UNBOUND_VERSION = 1.26.2
override UNBOUND_CONF_OPTS = \
	--disable-rpath --disable-debug --enable-pie --enable-relro-now \
	--with-conf-file=/etc/unbound/unbound.conf \
	--with-run-dir=/run/msd-dns --with-chroot-dir= \
	--with-pidfile=/run/msd-dns/unbound.pid \
	--with-rootkey-file=/etc/unbound/root.key --with-username=msd-dns \
	--with-libevent=$(STAGING_DIR)/usr --with-libexpat=$(STAGING_DIR)/usr \
	--with-ssl=$(STAGING_DIR)/usr --with-pthreads \
	--disable-tfo-client --disable-tfo-server --disable-dsa --disable-gost \
	--disable-subnet --disable-dnscrypt --disable-dnstap --disable-cachedb \
	--disable-ipsecmod --disable-ipset --disable-systemd --disable-event-api \
	--without-pyunbound --without-pythonmodule --without-dynlibmodule \
	--without-libnghttp2 --without-libngtcp2 --without-libhiredis \
	$(if $(filter y,$(BR2_ENABLE_LTO)),--enable-flto,--disable-flto)
override UNBOUND_USERS =
