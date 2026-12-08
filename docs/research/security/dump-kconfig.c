/* SPDX-License-Identifier: GPL-2.0-only */
#include <stdlib.h>
#include <string.h>
#include "lkc.h"
#ifndef MSD_BUILDROOT
#include "internal.h"
#endif

static void field(const char *s)
{
	putchar('"');
	for (; s && *s; s++) {
		if (*s == '"')
			putchar('"');
		putchar(*s);
	}
	putchar('"');
}

int main(int argc, char **argv)
{
	struct symbol *sym;
#ifdef MSD_BUILDROOT
	int i;
#endif
	if (argc != 3)
		return 2;
	conf_parse(argv[1]);
	if (conf_read(argv[2]))
		return 1;
	puts("symbol,value,type,source,line,prompt,direct_dependency");
#ifdef MSD_BUILDROOT
	for_all_symbols(i, sym) {
#else
	for_all_symbols(sym) {
#endif
		struct property *p;
		const char *source = "", *prompt = "";
		int line = 0;
		if (!sym->name || sym->type == S_UNKNOWN || sym->flags & SYMBOL_CONST)
			continue;
#ifdef MSD_BUILDROOT
		if (strncmp(sym->name, "BR2_", 4))
			continue;
#endif
		for (p = sym->prop; p; p = p->next) {
#ifdef MSD_BUILDROOT
			if (!*source && p->file) {
				source = p->file->name;
#else
			if (!*source && p->filename) {
				source = p->filename;
#endif
				line = p->lineno;
			}
			if (!*prompt && p->text)
				prompt = p->text;
		}
#ifndef MSD_BUILDROOT
		if (!*source && !list_empty(&sym->menus)) {
			struct menu *menu = list_first_entry(&sym->menus, struct menu, link);
			source = menu->filename;
			line = menu->lineno;
		}
#endif
		field(sym->name);
		putchar(',');
		field(sym_get_string_value(sym));
		putchar(',');
		field(sym_type_name(sym->type));
		putchar(',');
		field(source);
		printf(",%d,", line);
		field(prompt);
		printf(",%d\n", expr_calc_value(sym->dir_dep.expr));
	}
	return 0;
}
