static int firewall_policy(char *text)
{
    unsigned tables = 0, chains = 0, policies = 0, seen[4] = {0};
    unsigned chain = 0;
    int bad = 0;
    char *line = text;
    while (line && *line) {
        char *next = strchr(line, '\n');
        if (next) *next++ = 0;
        while (*line == ' ' || *line == '\t') line++;
        size_t size = strlen(line);
        while (size && (line[size - 1] == ' ' || line[size - 1] == '\t')) line[--size] = 0;
        if (!strncmp(line, "table ", 6)) {
            if (tables < 4) tables++;
            if (strcmp(line, "table inet msd_firewall {")) bad = 1;
        }
        if (!strncmp(line, "chain ", 6)) {
            if (chains < 4) chains++;
            char *name = line + 6;
            while (*name == ' ' || *name == '\t') name++;
            size_t n = strcspn(name, " \t");
            chain = n == 5 && !strncmp(name, "input", n) ? 1 :
                n == 7 && !strncmp(name, "forward", n) ? 2 :
                n == 6 && !strncmp(name, "output", n) ? 3 : 0;
            if (!chain) bad = 1;
        }
        if (!strncmp(line, "type ", 5)) {
            if (policies < 4) policies++;
            const char *name = chain == 1 ? "input" : chain == 2 ? "forward" : "output";
            char a[128], b[128];
            snprintf(a, sizeof(a), "type filter hook %s priority filter; policy %s;",
                     name, chain == 3 ? "accept" : "drop");
            snprintf(b, sizeof(b), "type filter hook %s priority 0; policy %s;",
                     name, chain == 3 ? "accept" : "drop");
            if (!chain || (strcmp(line, a) && strcmp(line, b))) bad = 1;
            if (seen[chain] < 4) seen[chain]++;
        }
        line = next;
    }
    return !(tables == 1 && chains == 3 && policies == 3 &&
             seen[1] == 1 && seen[2] == 1 && seen[3] == 1 && !bad);
}
