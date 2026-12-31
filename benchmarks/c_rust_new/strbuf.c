#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} strbuf;

static void sb_init(strbuf *b) {
    b->data = NULL;
    b->len = 0;
    b->cap = 0;
}

static void sb_reserve(strbuf *b, size_t extra) {
    if (b->len + extra + 1 <= b->cap) return;
    size_t cap = b->cap ? b->cap * 2 : 8;
    while (cap < b->len + extra + 1) cap *= 2;
    char *grown = realloc(b->data, cap);
    if (!grown) exit(1);
    b->data = grown;
    b->cap = cap;
}

static void sb_add(strbuf *b, const char *text) {
    size_t n = strlen(text);
    sb_reserve(b, n);
    memcpy(b->data + b->len, text, n + 1);
    b->len += n;
}

static void sb_free(strbuf *b) {
    free(b->data);
    sb_init(b);
}

int main(void) {
    strbuf b;
    sb_init(&b);
    const char *parts[] = {"alpha", ", ", "beta", ", ", "gamma delta epsilon"};
    for (int i = 0; i < 5; i++) sb_add(&b, parts[i]);
    printf("%s\n%zu %zu\n", b.data, b.len, b.cap);
    b.data[0] = 'A';
    printf("%s\n", b.data);
    sb_free(&b);
    printf("%zu\n", b.len);
    return 0;
}
