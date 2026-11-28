/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MSD_ACCEPT_HOOK_H
#define MSD_ACCEPT_HOOK_H
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>

int msd_accept_boundary(const char *, bool);
void msd_accept_classification(int, int);
void msd_accept_auth(int, unsigned);
const char *msd_accept_command(const char *);
const char *msd_accept_selection(void);
#endif
