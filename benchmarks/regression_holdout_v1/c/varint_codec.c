#include <stdint.h>
#include <stdio.h>

/* Unsigned LEB128 + ZigZag signed varint codec with strict truncation check. */
static uint64_t zigzag_encode(int64_t v) {
    return ((uint64_t)v << 1) ^ (uint64_t)(-(v < 0 ? 1 : 0));
}

static int64_t zigzag_decode(uint64_t u) {
    return (int64_t)((u >> 1) ^ (uint64_t)(-(int64_t)(u & 1ULL)));
}

static size_t uleb_encode(uint64_t v, uint8_t *out, size_t cap) {
    size_t n = 0;
    do {
        if (n >= cap) return 0;
        uint8_t byte = (uint8_t)(v & 0x7Fu);
        v >>= 7;
        if (v != 0) byte |= 0x80u;
        out[n++] = byte;
    } while (v != 0);
    return n;
}

static int uleb_decode(const uint8_t *in, size_t len, uint64_t *val_out, size_t *used_out) {
    uint64_t result = 0;
    unsigned shift = 0;
    for (size_t i = 0; i < len; i++) {
        uint8_t b = in[i];
        if (shift >= 64 || (shift == 63 && (b & 0x7Fu) > 1u)) return -1;
        result |= (uint64_t)(b & 0x7Fu) << shift;
        if ((b & 0x80u) == 0) {
            *val_out = result;
            *used_out = i + 1;
            return 0;
        }
        shift += 7;
    }
    return -2;
}

int main(void) {
    const int64_t vals[] = {
        0, -1, 1, -64, 63, 64, -128, 127, 16384,
        -2147483648LL, 2147483647LL,
        9223372036854775807LL, (-9223372036854775807LL - 1LL)
    };
    const size_t count = 13u;
    uint8_t buf[16];
    int ok = 0;
    size_t total_bytes = 0;
    for (size_t i = 0; i < count; i++) {
        uint64_t zz = zigzag_encode(vals[i]);
        size_t n = uleb_encode(zz, buf, 16u);
        uint64_t dec_zz = 0;
        size_t used = 0;
        int rc = uleb_decode(buf, n, &dec_zz, &used);
        int64_t back = zigzag_decode(dec_zz);
        if (rc == 0 && used == n && back == vals[i]) {
            ok++;
        }
        total_bytes += n;
    }
    uint8_t trunc[2] = {0x81u, 0x82u};
    uint64_t dummy = 0;
    size_t dused = 0;
    int trunc_rc = uleb_decode(trunc, 2u, &dummy, &dused);
    printf("ok=%d/%zu bytes=%zu trunc_rc=%d\n", ok, count, total_bytes, trunc_rc);
    return 0;
}
