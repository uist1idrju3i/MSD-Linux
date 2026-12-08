/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MSD_AUTH_STATE_H
#define MSD_AUTH_STATE_H

#include <stdbool.h>

#define MSD_AUTH_HASH_LENGTH 73
#define MSD_AUTH_HASH_SIZE (MSD_AUTH_HASH_LENGTH + 1)

enum msd_auth_state { MSD_AUTH_MISSING, MSD_AUTH_VALID, MSD_AUTH_INVALID };

bool msd_auth_hash_valid(const char *hash);
int msd_auth_load(int data_fd, char hash[MSD_AUTH_HASH_SIZE]);
int msd_auth_store(int data_fd, const char *hash);
int msd_auth_compose(int readonly_fd, int temporary_fd, const char *hash);

#endif
