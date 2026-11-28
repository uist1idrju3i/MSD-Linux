/* SPDX-License-Identifier: GPL-2.0-only */
#include <libcryptsetup.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
	struct crypt_device *cd = NULL;
	int r = crypt_init(&cd, "/dev/mmcblk0p7");
	if (r >= 0)
		r = crypt_load(cd, CRYPT_LUKS2, NULL);
	if (r >= 0 && argc == 2 && !strcmp(argv[1], "drop-pin"))
		r = crypt_keyslot_destroy(cd, 0);
	else if (r >= 0 && argc == 2 && !strcmp(argv[1], "unknown-label"))
		r = crypt_set_label(cd, "unknown", NULL);
	else if (r >= 0 && argc == 2 && !strcmp(argv[1], "inspect")) {
		unsigned slots = 0;
		for (int i = 0; i < crypt_keyslot_max(CRYPT_LUKS2); i++) {
			crypt_keyslot_info s = crypt_keyslot_status(cd, i);
			if (s == CRYPT_SLOT_ACTIVE || s == CRYPT_SLOT_ACTIVE_LAST) {
				if (i > 1) { r = -1; break; }
				slots |= 1U << i;
			}
		}
		if (r >= 0)
			printf("MSD_ACCEPT_METADATA label=%s slots=%u uuid=%s\n",
				crypt_get_label(cd), slots, crypt_get_uuid(cd));
	} else if (r >= 0)
		r = -1;
	crypt_free(cd);
	return r < 0 ? 1 : 0;
}
