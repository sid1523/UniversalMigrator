#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>
static const char *names[] = { "zero", "one", "two", NULL };
enum { NUM, WORD, END };
struct tok { int kind; const char *start; int len; };
static const char *name(int i) { if (i < 0 || i > 2) return NULL; return names[i]; }
static const char *skip(const char *s) { while (*s && isspace((unsigned char)*s)) s++; return s; }
static int word(const char **p, char *out, int cap) {
    const char *s = skip(*p); int n = 0;
    while (*s && !isspace((unsigned char)*s)) { if (n < cap - 1) out[n++] = *s; s++; }
    out[n] = 0; *p = s; return n;
}
static char *dup_upper(const char *s) { char *r = strdup(s); for (char *q = r; *q; q++) *q = toupper((unsigned char)*q); return r; }
static void rev(char *s) { char *e = s + strlen(s); while (s < --e) { char t = *s; *s++ = *e; *e = t; } }
int main(void) {
    const char *in = "  the quick  brown fox ";
    const char *cur = in; char w[8];
    while (word(&cur, w, sizeof w) > 0) { rev(w); printf("[%s]@%d ", w, (int)(cur - in)); }
    puts("");
    for (int i = 0; names[i]; i++) printf("%s ", names[i]);
    const char *q = name(1); printf("%s %d\n", q, name(9) == NULL);
    q = name(2); char *u = dup_upper(q); printf("%s %s\n", u, strlen(u) ? "y" : "n"); free(u);
    struct tok t = { WORD, "hello", 5 }; t.start = "world"; printf("%.*s %d\n", t.len - 1, t.start, t.kind);
    const char *f = strchr(in, 'q'); if (f) printf("%c%c %d\n", f[0], f[1], (int)strtol("42abc", NULL, 10));
    return 0;
}
