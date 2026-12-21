RAUC_CFLAGS = $(TARGET_CFLAGS) -DMSD_FETCH_SANDBOX

RAUC_CONF_OPTS += \
	-Dcreate=false \
	-Dstreaming_user=msd-fetch \
	-Dpkcs11_engine=false

HOST_RAUC_CONF_OPTS += \
	-Dgpt=disabled \
	-Dpkcs11_engine=false
