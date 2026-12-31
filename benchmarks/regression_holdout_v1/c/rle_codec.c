#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Run-length encoder/decoder with 0xFF escape marker for runs or literal 0xFF. */
#define ESC 0xFFu

typedef struct {
    size_t encoded_len;
    size_t decoded_len;
    int roundtrip_ok;
} RleStats;

static size_t rle_encode(const uint8_t *in, size_t in_len, uint8_t *out, size_t out_cap) {
    size_t i = 0;
    size_t o = 0;
    while (i < in_len) {
        uint8_t val = in[i];
        size_t run = 1;
        while (i + run < in_len && in[i + run] == val && run < 255) {
            run++;
        }
        if (run >= 3 || val == ESC) {
            if (o + 3 > out_cap) return 0;
            out[o++] = ESC;
            out[o++] = (uint8_t)run;
            out[o++] = val;
        } else {
            for (size_t k = 0; k < run; k++) {
                if (o >= out_cap) return 0;
                out[o++] = val;
            }
        }
        i += run;
    }
    return o;
}

static size_t rle_decode(const uint8_t *in, size_t in_len, uint8_t *out, size_t out_cap) {
    size_t i = 0;
    size_t o = 0;
    while (i < in_len) {
        uint8_t b = in[i++];
        if (b == ESC) {
            if (i + 1 >= in_len) return 0;
            uint8_t count = in[i++];
            uint8_t val = in[i++];
            if (o + count > out_cap) return 0;
            for (uint8_t k = 0; k < count; k++) {
                out[o++] = val;
            }
        } else {
            if (o >= out_cap) return 0;
            out[o++] = b;
        }
    }
    return o;
}

int main(void) {
    const uint8_t sample[] = {
        'A', 'A', 'A', 'A', 'A', 'B', 'C', 'C', 0xFF, 0xFF, 'D',
        0x00, 0x00, 0x00, 0x00, 'E', 'F', 'F', 'F'
    };
    uint8_t enc[128];
    uint8_t dec[128];
    size_t n_in = sizeof(sample);
    size_t n_enc = rle_encode(sample, n_in, enc, sizeof(enc));
    size_t n_dec = rle_decode(enc, n_enc, dec, sizeof(dec));
    RleStats st = {
        .encoded_len = n_enc,
        .decoded_len = n_dec,
        .roundtrip_ok = (n_dec == n_in && memcmp(sample, dec, n_in) == 0) ? 1 : 0,
    };
    printf("in=%zu enc=%zu dec=%zu ok=%d\n", n_in, st.encoded_len, st.decoded_len, st.roundtrip_ok);
    uint32_t sum = 0;
    for (size_t i = 0; i < n_enc; i++) {
        sum = sum * 31u + enc[i];
    }
    printf("hash=%u\n", sum);
    return 0;
}
