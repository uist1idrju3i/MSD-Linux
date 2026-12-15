#define main wifi_command_main
#include "../../package/msd-network/wifi.c"
#undef main
#include <assert.h>

static struct wifi_saved expected(const char *password)
{
    struct wifi_saved saved = {.magic = {'M','S','D','W','I','F','I',1},
        .ssid_length = 13, .ssid = "hwsim-fixture"};
    saved.password_length = strlen(password);
    memcpy(saved.password, password, saved.password_length);
    return saved;
}

static const char *classify(const struct wifi_saved *saved)
{
    struct wifi_saved old = expected("fixture-only-4578"), new = expected("fixture-wrong-4578");
    const char *result = !CRYPTO_memcmp(saved, &old, sizeof(old)) ? "OLD" :
        !CRYPTO_memcmp(saved, &new, sizeof(new)) ? "NEW" : NULL;
    OPENSSL_cleanse(&old, sizeof(old));
    OPENSSL_cleanse(&new, sizeof(new));
    return result;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    assert(!harden());
    if (!strcmp(argv[1], "self-test")) {
        struct wifi_saved value = expected("fixture-only-4578");
        assert(!strcmp(classify(&value), "OLD"));
        value = expected("fixture-wrong-4578");
        assert(!strcmp(classify(&value), "NEW"));
        for (size_t i = 0; i < sizeof(value); i++) {
            value = expected("fixture-only-4578");
            ((unsigned char *)&value)[i] ^= 1;
            assert(!classify(&value));
        }
        OPENSSL_cleanse(&value, sizeof(value));
        puts("PERSIST_CLASSIFIER_NEGATIVE=PASS");
        return 0;
    }
    struct wifi_saved saved = {0};
    int result = store_load(&saved);
    const char *adopted = !result ? classify(&saved) :
        result == 1 && !strcmp(argv[1], "initial") ? "ABSENT" : NULL;
    OPENSSL_cleanse(&saved, sizeof(saved));
    if (!adopted) return 1;
    printf("PERSIST_ADOPTED=%s\n", adopted);
    return 0;
}
