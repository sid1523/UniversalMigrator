#include <stdio.h>
#include <string.h>

static int count_zeros(const char *buf, int n) {
    int z = 0;
    for (int i = 0; i < n; i++) {
        if (buf[i] == '\0') z++;
    }
    return z;
}

int main(void) {
    char dst[16];
    char trunc[8];
    strncpy(dst, "alpha", 16);
    printf("dst=[%s] zeros=%d nlen3=%zu nlen20=%zu\n",
           dst, count_zeros(dst, 16), strnlen(dst, 3), strnlen(dst, 20));

    strncat(dst, "-beta-gamma", 5);
    printf("cat=[%s] cmp5=%d cmp7=%d\n",
           dst, strncmp(dst, "alpha-XYZ", 6) == 0, strncmp(dst, "alpha-XYZ", 7) > 0);

    memset(trunc, 'X', 8);
    strncpy(trunc, "0123456789", 7);
    trunc[7] = '\0';
    printf("trunc=[%s] len=%zu\n", trunc, strlen(trunc));

    char empty[8];
    strncpy(empty, "", 8);
    strncat(empty, "ok!", 2);
    printf("empty=[%s] len=%zu\n", empty, strnlen(empty, 8));
    return 0;
}
