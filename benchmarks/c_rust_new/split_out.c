#include <stdio.h>
#include <string.h>

/* Advance *cursor past one field and copy it to out. */
static int next_field(const char **cursor, char *out, int size) {
    const char *p = *cursor;
    int n = 0;
    if (*p == '\0') return 0;
    while (*p != '\0' && *p != ',') {
        if (n < size - 1) out[n++] = *p;
        p++;
    }
    out[n] = '\0';
    if (*p == ',') p++;
    *cursor = p;
    return 1;
}

static void min_max(const int *v, int n, int *lo, int *hi) {
    *lo = *hi = v[0];
    for (int i = 1; i < n; i++) {
        if (v[i] < *lo) *lo = v[i];
        if (v[i] > *hi) *hi = v[i];
    }
}

int main(void) {
    const char *line = "red,green,,ultraviolet,blue";
    char field[8];
    int lengths[8];
    int count = 0;
    while (next_field(&line, field, sizeof field)) {
        printf("[%s]\n", field);
        lengths[count++] = (int)strlen(field);
    }
    int lo, hi;
    min_max(lengths, count, &lo, &hi);
    printf("%d fields, %d..%d\n", count, lo, hi);
    return 0;
}
