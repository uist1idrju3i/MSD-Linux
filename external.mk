include $(sort $(wildcard $(BR2_EXTERNAL_MSD_PATH)/package/*/*.mk))
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/auth.mk

ifneq ($(filter -fstrict-flex-arrays=3,$(call qstrip,$(BR2_TARGET_OPTIMIZATION))),)
BUSYBOX_CFLAGS += -fstrict-flex-arrays=0
endif

ifeq ($(BR2_PACKAGE_M5STACK_CARDPUTERZERO),y)
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/reduction.mk
endif
