#include "smaz.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static void check_roundtrip(char *input, int size) {
    char compressed[2048];
    char restored[512];
    int encoded = smaz_compress(input, size, compressed, (int)sizeof compressed);
    assert(encoded >= 0 && encoded <= (int)sizeof compressed);
    int decoded = smaz_decompress(compressed, encoded, restored, (int)sizeof restored);
    assert(decoded == size);
    assert(memcmp(input, restored, (size_t)size) == 0);
    printf("%d -> %d -> %d\n", size, encoded, decoded);
}

int main(void) {
    char empty[] = "";
    char text[] = "the quick brown fox jumps over the lazy dog";
    char binary[256];
    for (unsigned i = 0; i < sizeof binary; ++i) {
        binary[i] = (char)(unsigned char)i;
    }
    check_roundtrip(empty, 0);
    check_roundtrip(text, (int)strlen(text));
    check_roundtrip(binary, 1);
    check_roundtrip(binary, (int)sizeof binary);
    char small[1];
    assert(smaz_compress(text, (int)strlen(text), small, (int)sizeof small) > (int)sizeof small);
    return 0;
}
