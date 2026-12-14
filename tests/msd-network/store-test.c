#define main wifi_command_main
#include "../../package/msd-network/wifi.c"
#undef main
#include <assert.h>

int main(int argc, char **argv)
{
    assert(argc == 2);
    assert(!harden());
    struct wifi_saved saved = {.magic = {'M','S','D','W','I','F','I',1},
        .ssid_length = 4, .password_length = 12, .ssid = "test", .password = "test-secret!"};
    int result;
    if (!strcmp(argv[1], "load")) result = store_load(&saved);
    else if (!strcmp(argv[1], "erase")) result = store_change(NULL, true, -1);
    else {
        if (!strcmp(argv[1], "replace")) saved.ssid[0] = 'n';
        result = store_change(&saved, false, -1);
    }
    OPENSSL_cleanse(&saved, sizeof(saved));
    for (size_t i = 0; i < sizeof(saved); i++) assert(!((unsigned char *)&saved)[i]);
    printf("store_result=%d\n", result);
    return 0;
}
