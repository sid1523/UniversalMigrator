#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    uint8_t version;
    uint8_t kind;
    uint16_t length;
} FrameHdr;

static uint16_t crc16_ccitt(const uint8_t *data, int n) {
    uint16_t crc = 0xFFFFu;
    for (int i = 0; i < n; i++) {
        crc = (uint16_t)(crc ^ (uint16_t)((uint16_t)data[i] << 8));
        for (int b = 0; b < 8; b++) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static int encode_frame(FrameHdr h, const uint8_t *payload, uint8_t *out) {
    out[0] = h.version;
    out[1] = h.kind;
    out[2] = (uint8_t)((h.length >> 8) & 0xFFu);
    out[3] = (uint8_t)(h.length & 0xFFu);
    for (int i = 0; i < (int)h.length; i++) {
        out[4 + i] = payload[i];
    }
    uint16_t crc = crc16_ccitt(out, 4 + (int)h.length);
    out[4 + (int)h.length] = (uint8_t)((crc >> 8) & 0xFFu);
    out[5 + (int)h.length] = (uint8_t)(crc & 0xFFu);
    return 6 + (int)h.length;
}

int main(void) {
    uint8_t payload[6] = { 0x48, 0x65, 0x6C, 0x6C, 0x6F, 0xFF };
    uint8_t *wire = (uint8_t *)calloc(16, sizeof(uint8_t));
    if (wire == NULL) return 1;
    FrameHdr h = { .version = 1u, .kind = 7u, .length = 6u };
    int total = encode_frame(h, payload, wire);
    printf("len=%d:", total);
    for (int i = 0; i < total; i++) {
        printf(" %02X", (unsigned)wire[i]);
    }
    putchar('\n');
    uint16_t check = crc16_ccitt(wire, total);
    printf("verify=%04X ok=%d\n", (unsigned)check, check == 0u ? 1 : 0);
    free(wire);
    return check == 0u ? 0 : 2;
}
