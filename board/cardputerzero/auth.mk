SUDO_CONF_OPTS += \
	--disable-log-server \
	--disable-log-client \
	--with-rundir=/run/sudo \
	--with-vardir=/run/sudo \
	--with-iologdir=/run/sudo/io \
	--with-relaydir=/run/sudo/relay

LIBXCRYPT_CONF_OPTS += --enable-hashes=yescrypt,sha512crypt
