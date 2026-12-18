include $(sort $(wildcard $(BR2_EXTERNAL_MSD_PATH)/package/*/*.mk))
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/auth.mk
ifeq ($(BR2_PACKAGE_M5STACK_CARDPUTERZERO),y)
include $(BR2_EXTERNAL_MSD_PATH)/board/cardputerzero/reduction.mk
endif
