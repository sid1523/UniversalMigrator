#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint32_t crc32_ieee(const uint8_t *data, size_t len) {
    uint32_t table[256];
    for (uint32_t i = 0; i < 256u; i++) {
        uint32_t c = i;
        for (int b = 0; b < 8; b++) {
            c = (c & 1u) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        }
        table[i] = c;
    }
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; i++) {
        crc = table[(crc ^ data[i]) & 0xFFu] ^ (crc >> 8);
    }
    return crc ^ 0xFFFFFFFFu;
}

static uint64_t fnv1a_64(const uint8_t *data, size_t len) {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)data[i];
        h *= 1099511628211ULL;
    }
    return h;
}

int main(void) {
    const char *msg = "123456789";
    const uint8_t *bytes = (const uint8_t *)msg;
    size_t len = strlen(msg);
    printf("crc32=0x%08X fnv=%llu\n", crc32_ieee(bytes, len), (unsigned long long)fnv1a_64(bytes, len));

    const uint8_t binary[] = {0x00, 0xFF, 0x80, 0x7F, 0x01, 0xFE};
    printf("bin_crc=0x%08X bin_fnv=%llu\n",
           crc32_ieee(binary, sizeof(binary)),
           (unsigned long long)fnv1a_64(binary, sizeof(binary)));
    return 0;
}
