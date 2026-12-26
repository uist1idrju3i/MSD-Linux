include $(sort $(wildcard $(BR2_EXTERNAL_MSD_PATH)/package/*/*.mk))
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/auth.mk

ifneq ($(filter -fstrict-flex-arrays=3,$(call qstrip,$(BR2_TARGET_OPTIMIZATION))),)
BUSYBOX_CFLAGS += -fstrict-flex-arrays=0
endif

ifneq ($(filter -fharden-control-flow-redundancy,$(call qstrip,$(BR2_TARGET_OPTIMIZATION))),)
LINUX_CFLAGS += -fno-harden-control-flow-redundancy
endif

ifeq ($(BR2_PACKAGE_M5STACK_CARDPUTERZERO),y)
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/reduction.mk
endif
