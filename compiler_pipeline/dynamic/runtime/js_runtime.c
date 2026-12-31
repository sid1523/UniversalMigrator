#ifdef _WIN32
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#include <fcntl.h>
#include <io.h>
#define getcwd _getcwd
#else
#define _GNU_SOURCE
#include <pthread.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define JS_RUNTIME_ITSELF
#include "js_runtime.h"

/* ---- memory ---- */
static char *arena; static size_t arena_left;
static void *take(size_t n) { /* zeroed memory that lives as long as the program */
    void *p;
    n = (n + 15) & ~(size_t)15;
    if (n > 65536) { p = calloc(1, n); if (!p) { fputs("out of memory\n", stderr); exit(134); } return p; }
    if (n > arena_left) { arena = (char *)calloc(1, 1 << 20); if (!arena) { fputs("out of memory\n", stderr); exit(134); } arena_left = 1 << 20; }
    p = arena; arena += n; arena_left -= n; return p;
}
static Val *grow(Val *old, int n, int *cap, int need) {
    int c = *cap * 2 > need ? *cap * 2 : need; Val *p;
    if (c < 8) c = 8;
    p = (Val *)take(sizeof(Val) * (size_t)c); if (n) memcpy(p, old, sizeof(Val) * (size_t)n); *cap = c; return p;
}
Val *js_cell(Val v) { Val *p = (Val *)take(sizeof(Val)); *p = v; return p; }

/* ---- errors ---- */
int js_failed; static Val js_error; static int depth;
#define FAIL if (js_failed) return JS_UNDEF
void js_throw(Val v) { js_failed = 1; js_error = v; }
Val js_take(void) { Val v = js_error; js_failed = 0; js_error = JS_UNDEF; return v; }

/* ---- strings ---- */
static Str *new_str(int n, char16_t **d) { Str *s = (Str *)take(sizeof(Str)); *d = (char16_t *)take(sizeof(char16_t) * ((size_t)n + 1)); s->len = n; s->d = *d; return s; }
static Str *ascii_n(const char *p, int n) { char16_t *d; Str *s = new_str(n, &d); int i; for (i = 0; i < n; i++) d[i] = (unsigned char)p[i]; return s; }
static Str *ascii(const char *p) { return ascii_n(p, (int)strlen(p)); }
Val js_ascii(const char *p) { return js_str(ascii(p)); }
static uint32_t hash_str(Str *s) { if (!s->hash) { uint32_t h = 2166136261u; int i; for (i = 0; i < s->len; i++) h = (h ^ s->d[i]) * 16777619u; s->hash = h ? h : 1; } return s->hash; }
static int same_str(Str *a, Str *b) { return a == b || (a->len == b->len && hash_str(a) == hash_str(b) && !memcmp(a->d, b->d, sizeof(char16_t) * (size_t)a->len)); }
static int is_text(Str *s, const char *p) { int i; for (i = 0; i < s->len; i++) if (!p[i] || s->d[i] != (unsigned char)p[i]) return 0; return !p[i]; }
/* A text that ends where its buffer is filled grows in place, so that adding to a text again and again stays cheap. */
struct Room { int used, cap; };
static Str *concat(Str *a, Str *b) {
    char16_t *d; Str *s; int n; if (!a->len) return b; if (!b->len) return a; if (a->len > 500000000 - b->len) { fputs("out of memory\n", stderr); exit(134); } 
    n = a->len + b->len;
    if (n < 64) s = new_str(n, &d);
    else {
        s = (Str *)take(sizeof(Str)); s->len = n;
        if (a->room && a->d + a->len == a->start + a->room->used && a->room->cap - a->room->used >= b->len) { s->d = a->d; s->start = a->start; s->room = a->room; a->room->used += b->len; memcpy((char16_t *)s->d + a->len, b->d, sizeof(char16_t) * (size_t)b->len); return s; }
        s->room = (Room *)take(sizeof(Room)); s->room->cap = n * 2; s->room->used = n; d = (char16_t *)take(sizeof(char16_t) * (size_t)n * 2); s->d = s->start = d;
    }
    memcpy(d, a->d, sizeof(char16_t) * (size_t)a->len); memcpy(d + a->len, b->d, sizeof(char16_t) * (size_t)b->len); return s;
}
static Str *cut(Str *s, int a, int b) { Str *r; if (a <= 0 && b >= s->len) return s; r = (Str *)take(sizeof(Str)); r->len = b > a ? b - a : 0; r->d = s->d + a; return r; }
static Str *from_utf8(const char *p, int n) {
    char16_t *d; Str *s = new_str(n, &d); int i = 0, k = 0;
    while (i < n) {
        unsigned c = (unsigned char)p[i++]; int more = c < 0x80 ? 0 : c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : 1; if (more) c &= 0x3f >> more;
        while (more-- > 0 && i < n) c = c << 6 | ((unsigned char)p[i++] & 63);
        if (c > 0xffff) { c -= 0x10000; d[k++] = (char16_t)(0xd800 + (c >> 10)); d[k++] = (char16_t)(0xdc00 + (c & 1023)); } else d[k++] = (char16_t)c;
    }
    s->len = k; return s;
}
static char *to_utf8(Str *s, int *len) {
    char *r = (char *)malloc((size_t)s->len * 3 + 1); int i, k = 0;
    if (!r) exit(134);
    for (i = 0; i < s->len; i++) {
        unsigned c = s->d[i];
        if (c >= 0xd800 && c < 0xdc00 && i + 1 < s->len && s->d[i + 1] >= 0xdc00 && s->d[i + 1] < 0xe000) c = 0x10000 + ((c - 0xd800) << 10) + (s->d[++i] - 0xdc00u); else if (c >= 0xd800 && c < 0xe000) c = 0xfffd;
        if (c < 0x80) r[k++] = (char)c; else if (c < 0x800) { r[k++] = (char)(0xc0 | c >> 6); r[k++] = (char)(0x80 | (c & 63)); } else if (c < 0x10000) { r[k++] = (char)(0xe0 | c >> 12); r[k++] = (char)(0x80 | (c >> 6 & 63)); r[k++] = (char)(0x80 | (c & 63)); } else { r[k++] = (char)(0xf0 | c >> 18); r[k++] = (char)(0x80 | (c >> 12 & 63)); r[k++] = (char)(0x80 | (c >> 6 & 63)); r[k++] = (char)(0x80 | (c & 63)); }
    }
    r[k] = 0; if (len) *len = k; return r;
}

/* ---- objects ---- */
static Obj *object_proto, *function_proto, *array_proto, *global_object, *string_proto, *number_proto, *boolean_proto, *symbol_proto, *bigint_proto, *names;
static Val to_primitive, has_instance; static Str *s_length, *s_prototype, *s_constructor, *s_name, *s_object;
static Val S(const char *p) { return js_str(ascii(p)); }
static Obj *new_obj(Obj *proto) { Obj *o = (Obj *)take(sizeof(Obj)); o->proto = proto; o->cls = s_object; return o; }
static Obj *new_arr(int cap) { Obj *o = new_obj(array_proto); o->kind = K_ARR; o->cls = names ? names->props[0].v.u.s : s_object; if (cap) { o->a = (Val *)take(sizeof(Val) * (size_t)cap); o->acap = cap; } return o; }
static void add(Obj *o, Val v) { if (o->n == o->acap) o->a = grow(o->a, o->n, &o->acap, o->n + 1); o->a[o->n++] = v; }
static uint32_t hash_key(Val k) { return k.t == T_STR ? hash_str(k.u.s) : (uint32_t)((uintptr_t)k.u.p >> 4) * 2654435761u; }
static int same_key(Val a, Val b) { return a.t == b.t && (a.t == T_STR ? same_str(a.u.s, b.u.s) : a.u.p == b.u.p); }
static void reindex(Obj *o, int cap) { int i, j; o->icap = cap; o->index = (int *)take(sizeof(int) * (size_t)cap); for (i = 0; i < o->np; i++) if (o->props[i].k.t != T_HOLE) { j = (int)(hash_key(o->props[i].k) & (uint32_t)(cap - 1)); while (o->index[j]) j = (j + 1) & (cap - 1); o->index[j] = i + 1; } }
static Prop *find(Obj *o, Val k) {
    int i, j;
    if (!o->index) { for (i = 0; i < o->np; i++) if (same_key(o->props[i].k, k)) return &o->props[i]; return NULL; }
    for (j = (int)(hash_key(k) & (uint32_t)(o->icap - 1)); (i = o->index[j]) != 0; j = (j + 1) & (o->icap - 1)) if (same_key(o->props[i - 1].k, k)) return &o->props[i - 1];
    return NULL;
}
static Prop *place(Obj *o, Val k) { /* the property k, new when there is none */
    Prop *p = find(o, k); int j;
    if (p) return p;
    if (o->np == o->cap) {
        int i, m = 0, c = o->live * 2 > 4 ? o->live * 2 : 4; Prop *q = (Prop *)take(sizeof(Prop) * (size_t)c);
        for (i = 0; i < o->np; i++) if (o->props[i].k.t != T_HOLE) q[m++] = o->props[i];
        o->props = q; o->np = m; o->cap = c; o->index = NULL;
        if (c > 8) { int ic = 32; while (ic < c * 2) ic *= 2; reindex(o, ic); }
    }
    p = &o->props[o->np++]; o->live++; p->k = k; p->v = p->set = JS_UNDEF; p->flags = 7;
    if (o->index) { j = (int)(hash_key(k) & (uint32_t)(o->icap - 1)); while (o->index[j]) j = (j + 1) & (o->icap - 1); o->index[j] = o->np; }
    return p;
}
static void drop(Obj *o, Val k) { Prop *p = find(o, k); if (p) { p->k = JS_HOLE; p->v = p->set = JS_UNDEF; o->live--; if (o->index) reindex(o, o->icap); } }
static void put(Obj *o, Val k, Val v, int flags) { Prop *p = place(o, k); p->v = v; p->set = JS_UNDEF; p->flags = (uint8_t)flags; }
static Val intrinsic(const char *n) { Prop *p = names ? find(names, S(n)) : NULL; return p ? p->v : JS_UNDEF; }

static void flush(void);
static Val trap_text(Str *what) { char *t = to_utf8(what, NULL); flush(); fprintf(stderr, "umig trap: %s has no counterpart in this program\n", t); fflush(stderr); _Exit(70); return JS_UNDEF; }
Val js_trap(Val what) { return trap_text(js_str_(what).u.s); }
static Val trap(const char *what) { return trap_text(ascii(what)); }
static Val error3(const char *type, Str *message) { static Val f; Val a[2], e; if (f.t != T_OBJ) f = intrinsic("error"); a[0] = S(type); a[1] = js_str(message); e = js_call(f, JS_UNDEF, 2, a); if (!js_failed) js_throw(e); return JS_UNDEF; }
static Val type_error(const char *m) { return error3("TypeError", ascii(m)); }
static Str *join3(const char *a, Str *b, const char *c) { return concat(concat(ascii(a), b), ascii(c)); }
#define IS_OBJ(v) ((v).t == T_OBJ)
#define MISSING(v) if (IS_OBJ(v) && (v).u.o->kind == K_MISSING) trap_text((v).u.o->name)

Val js_fn(Code code, Val name, int length, int n, Val **cells) {
    Obj *f = new_obj(function_proto); int i;
    f->kind = K_FN; f->callable = 1; f->code = code; f->cls = names ? names->props[1].v.u.s : s_object;
    if (n) { f->env = (Val **)take(sizeof(Val *) * (size_t)n); for (i = 0; i < n; i++) f->env[i] = cells[i]; }
    put(f, js_str(s_length), js_num(length), 4); put(f, js_str(s_name), name, 4);
    return js_obj_val(f);
}
Val js_obj(void) { return js_obj_val(new_obj(object_proto)); }
Val js_arr(int n, Val *a) { Obj *o = new_arr(n); if (n) memcpy(o->a, a, sizeof(Val) * (size_t)n); o->n = n; return js_obj_val(o); }
static Val index_key(int i) { char b[16]; sprintf(b, "%d", i); return S(b); }
Val js_arguments(int n, Val *a) { Obj *o = new_obj(object_proto); int i; for (i = 0; i < n; i++) put(o, index_key(i), a[i], 7); put(o, js_str(s_length), js_num(n), 5); put(o, intrinsic("@iterator"), intrinsic("argumentsIterator"), 5); o->cls = ascii("Arguments"); return js_obj_val(o); }
Val js_push(Val a, Val v) { add(a.u.o, v); return JS_UNDEF; }
Val js_missing(Val name) { Obj *o = new_obj(NULL); o->kind = K_MISSING; o->name = name.u.s; return js_obj_val(o); }
Val js_regex(Val source, Val flags) { Val a[2]; a[0] = source; a[1] = flags; return js_call(intrinsic("regexp"), JS_UNDEF, 2, a); }
Val js_sloppy(Val v) { return v.t == T_UNDEF || v.t == T_NULL ? js_obj_val(global_object) : js_n_box(v); }
static Obj *proto_of(Val v) { return v.t == T_STR ? string_proto : v.t == T_NUM ? number_proto : v.t == T_BOOL ? boolean_proto : v.t == T_SYM ? symbol_proto : bigint_proto; }
Val js_n_box(Val v) {
    Obj *o; int i;
    if (IS_OBJ(v)) return v;
    if (v.t == T_UNDEF || v.t == T_NULL) return js_obj();
    o = new_obj(proto_of(v)); o->slot = v; o->cls = ascii(v.t == T_STR ? "String" : v.t == T_NUM ? "Number" : v.t == T_BOOL ? "Boolean" : v.t == T_SYM ? "Symbol" : "BigInt");
    if (v.t == T_STR) { for (i = 0; i < v.u.s->len; i++) put(o, index_key(i), js_str(cut(v.u.s, i, i + 1)), 2); put(o, js_str(s_length), js_num(v.u.s->len), 0); }
    return js_obj_val(o);
}

/* ---- integers of any size: decimal places in groups of four, lowest first ---- */
struct Big { int neg, n; int *d; };
static Big *big_new(int n) { Big *b = (Big *)take(sizeof(Big)); b->n = n; b->d = (int *)take(sizeof(int) * (size_t)(n + 1)); return b; }
static Big *big_trim(Big *b) { while (b->n && !b->d[b->n - 1]) b->n--; if (!b->n) b->neg = 0; return b; }
static Val big_val(Big *b) { Val v; v.t = T_BIG; v.u.g = big_trim(b); return v; }
static int mag_cmp(Big *a, Big *b) { int i; if (a->n != b->n) return a->n < b->n ? -1 : 1; for (i = a->n - 1; i >= 0; i--) if (a->d[i] != b->d[i]) return a->d[i] < b->d[i] ? -1 : 1; return 0; }
static int big_cmp(Big *a, Big *b) { if (a->neg != b->neg) return a->neg ? -1 : 1; return a->neg ? mag_cmp(b, a) : mag_cmp(a, b); }
static Big *big_add(Big *a, Big *b, int sub) {
    int bn = sub ? !b->neg : b->neg, i, c = 0, n = a->n > b->n ? a->n : b->n; Big *r = big_new(n + 1), *x = a, *y = b;
    if (a->neg == bn) { for (i = 0; i < n || c; i++) { c += (i < a->n ? a->d[i] : 0) + (i < b->n ? b->d[i] : 0); r->d[i] = c % 10000; c /= 10000; } r->neg = a->neg; }
    else { r->neg = a->neg; if (mag_cmp(a, b) < 0) { x = b; y = a; r->neg = bn; } for (i = 0; i < x->n; i++) { c += x->d[i] - (i < y->n ? y->d[i] : 0); r->d[i] = c < 0 ? c + 10000 : c; c = c < 0 ? -1 : 0; } }
    return big_trim(r);
}
static Big *big_mul(Big *a, Big *b) { Big *r = big_new(a->n + b->n + 1); int i, j; for (i = 0; i < a->n; i++) { long long c = 0; for (j = 0; j < b->n || c; j++) { c += r->d[i + j] + (long long)a->d[i] * (j < b->n ? b->d[j] : 0); r->d[i + j] = (int)(c % 10000); c /= 10000; } } r->neg = a->neg != b->neg; return big_trim(r); }
static Big *big_int(long long v) { Big *b = big_new(6); int i = 0; unsigned long long u = v < 0 ? 0 - (unsigned long long)v : (unsigned long long)v; b->neg = v < 0; while (u) { b->d[i++] = (int)(u % 10000); u /= 10000; } b->n = i; return b; }
static Big *big_div(Big *a, Big *b, Big **rest) {
    Big *q = big_new(a->n + 1), *r = big_new(a->n + 2), *m = big_new(b->n), *x = big_new(a->n); int i, j;
    memcpy(m->d, b->d, sizeof(int) * (size_t)b->n); memcpy(x->d, a->d, sizeof(int) * (size_t)a->n); r->n = 0;
    for (i = a->n - 1; i >= 0; i--) {
        int lo = 0, hi = 9999;
        for (j = r->n; j > 0; j--) r->d[j] = r->d[j - 1]; r->d[0] = x->d[i]; r->n++; big_trim(r);
        while (lo < hi) { int mid = (lo + hi + 1) / 2; if (mag_cmp(big_mul(m, big_int(mid)), r) <= 0) lo = mid; else hi = mid - 1; }
        if (lo) { Big *s = big_add(r, big_mul(m, big_int(lo)), 1); memset(r->d, 0, sizeof(int) * (size_t)(a->n + 2)); memcpy(r->d, s->d, sizeof(int) * (size_t)s->n); r->n = s->n; }
        q->d[i] = lo;
    }
    q->neg = a->neg != b->neg; r->neg = a->neg; *rest = big_trim(r); return big_trim(q);
}
static Big *big_pow(Big *a, long long e) { Big *r = big_int(1); while (e) { if (e & 1) r = big_mul(r, a); a = big_mul(a, a); e >>= 1; } return r; }
/* a & b, a | b and a ^ b (op 5, 6 and 7) on two's complement in 16-bit pieces. */
static void big_words(Big *a, uint16_t *w, int n) {
    int *d = (int *)malloc(sizeof(int) * (size_t)(a->n + 1)), i, k, carry = 1; memcpy(d, a->d, sizeof(int) * (size_t)a->n);
    for (k = 0; k < n; k++) {
        int rest = 0; for (i = a->n - 1; i >= 0; i--) { int v = rest * 10000 + d[i]; d[i] = v / 65536; rest = v % 65536; }
        if (a->neg) { rest = (rest ^ 0xffff) + carry; carry = rest >> 16; rest &= 0xffff; }
        w[k] = (uint16_t)rest;
    }
    free(d);
}
static Big *big_bits(int op, Big *a, Big *b) {
    int n = (a->n > b->n ? a->n : b->n) + 1, i, j, used = 0, neg, carry = 1; Big *r = big_new(n * 5 / 4 + 2);
    uint16_t *x = (uint16_t *)malloc(sizeof(uint16_t) * (size_t)n * 2), *y = x + n;
    big_words(a, x, n); big_words(b, y, n);
    for (i = 0; i < n; i++) x[i] = (uint16_t)(op == 5 ? x[i] & y[i] : op == 6 ? x[i] | y[i] : x[i] ^ y[i]);
    neg = x[n - 1] >> 15;
    if (neg) for (i = 0; i < n; i++) { int v = (x[i] ^ 0xffff) + carry; carry = v >> 16; x[i] = (uint16_t)v; }
    for (i = n - 1; i >= 0; i--) { long long c = x[i]; for (j = 0; j < used || c; j++) { c += (long long)r->d[j] * 65536; r->d[j] = (int)(c % 10000); c /= 10000; } used = j; }
    free(x); r->neg = neg; return big_trim(r);
}
static double big_num(Big *a) { char *s = (char *)malloc((size_t)a->n * 4 + 2), *p = s; double d; int i; for (i = a->n - 1; i >= 0; i--) p += sprintf(p, "%04d", a->d[i]); *p = 0; d = strtod(s, NULL); free(s); return a->neg ? -d : d; }
static Big *big_text(Str *s, int from, int radix) {
    Big *r = big_int(0), *m = big_int(radix); int i, neg = 0; if (radix == 10 && from < s->len && (s->d[from] == '-' || s->d[from] == '+')) neg = s->d[from++] == '-';
    if (from >= s->len) return NULL;
    for (i = from; i < s->len; i++) { int c = s->d[i]; c = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'z' ? c - 87 : c >= 'A' && c <= 'Z' ? c - 55 : 99; if (c >= radix) return NULL; r = big_add(big_mul(r, m), big_int(c), 0); }
    r->neg = neg; return big_trim(r);
}
Val js_bigint(Val s) { return big_val(big_text(s.u.s, 0, 10)); }
static long long big_small(Big *a) { long long r = 0; int i; if (a->n > 4) trap("a shift or power of a BigInt by a huge number"); for (i = a->n - 1; i >= 0; i--) r = r * 10000 + a->d[i]; return a->neg ? -r : r; }
Val js_n_bigNum(Val v) { return js_num(big_num(v.u.g)); }
Val js_n_bigStr(Val v, Val radix) {
    Big *a = v.u.g, *b, *r; int n = 0, cap, i, x = (int)radix.u.n, neg = a->neg; char *s; Val out;
    if (!a->n) return S("0");
    cap = a->n * 14 + 8; s = (char *)malloc((size_t)cap); b = big_int(x);
    if (x == 10) { n = sprintf(s, "%s%d", neg ? "-" : "", a->d[a->n - 1]); for (i = a->n - 2; i >= 0; i--) n += sprintf(s + n, "%04d", a->d[i]); }
    else { Big *c = big_new(a->n); memcpy(c->d, a->d, sizeof(int) * (size_t)a->n); while (c->n) { c = big_div(c, b, &r); s[n++] = "0123456789abcdefghijklmnopqrstuvwxyz"[r->n ? r->d[0] : 0]; } if (neg) s[n++] = '-'; for (i = 0; i < n / 2; i++) { char t = s[i]; s[i] = s[n - 1 - i]; s[n - 1 - i] = t; } }
    out = js_str(ascii_n(s, n)); free(s); return out;
}

/* ---- conversions ---- */
static int is_space(int c) { return c == ' ' || (c >= 9 && c <= 13) || c == 0xa0 || c == 0xfeff || c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000; }
static double parse(Str *t) {
    int a = 0, b = t->len, i; char buf[64], *s = buf, *end; double d;
    while (a < b && is_space(t->d[a])) a++;
    while (b > a && is_space(t->d[b - 1])) b--;
    if (a == b) return 0;
    if (b - a > 2 && t->d[a] == '0') { int c = t->d[a + 1] | 32, r = c == 'x' ? 16 : c == 'o' ? 8 : c == 'b' ? 2 : 0; if (r) { Big *g = big_text(cut(t, 0, b), a + 2, r); return g ? big_num(g) : NAN; } }
    if (b - a >= 63) s = (char *)malloc((size_t)(b - a) + 1);
    for (i = a; i < b; i++) s[i - a] = t->d[i] < 128 ? (char)t->d[i] : '?';
    s[b - a] = 0;
    if (!strcmp(s, "Infinity") || !strcmp(s, "+Infinity")) d = INFINITY; else if (!strcmp(s, "-Infinity")) d = -INFINITY;
    else { d = strspn(s, "0123456789.eE+-") == (size_t)(b - a) ? strtod(s, &end) : (end = s, NAN); if (*end || end == s) d = NAN; }
    if (s != buf) free(s);
    return d;
}
static Str *num_text(double d) {
    char s[40], digits[24], out[64], *p = out; int k = 0, n, i, q;
    if (fabs(d) < 1e15 && d == (double)(long long)d) { sprintf(s, "%lld", (long long)d); return ascii(s); }
    if (d != d) return ascii("NaN");
    if (isinf(d)) return ascii(d > 0 ? "Infinity" : "-Infinity");
    if (d < 0) { *p++ = '-'; d = -d; }
    for (q = 0; q < 17; q++) { sprintf(s, "%.*e", q, d); if (strtod(s, NULL) == d) break; }
    for (i = 0; s[i] != 'e'; i++) if (s[i] != '.') digits[k++] = s[i];
    n = atoi(s + i + 1) + 1; while (k > 1 && digits[k - 1] == '0') k--; digits[k] = 0;
    if (k <= n && n <= 21) { p += sprintf(p, "%s", digits); for (i = k; i < n; i++) *p++ = '0'; *p = 0; }
    else if (0 < n && n <= 21) sprintf(p, "%.*s.%s", n, digits, digits + n);
    else if (-6 < n && n <= 0) { *p++ = '0'; *p++ = '.'; for (i = 0; i < -n; i++) *p++ = '0'; strcpy(p, digits); }
    else { int e = n - 1; p += sprintf(p, "%c", digits[0]); if (k > 1) p += sprintf(p, ".%s", digits + 1); sprintf(p, "e%c%d", e < 0 ? '-' : '+', e < 0 ? -e : e); }
    return ascii(out);
}
int js_truthy(Val v) {
    switch (v.t) { case T_BOOL: return v.u.b; case T_NUM: return v.u.n == v.u.n && v.u.n != 0; case T_STR: return v.u.s->len > 0; case T_BIG: return v.u.g->n > 0; case T_OBJ: MISSING(v); return 1; case T_SYM: return 1; default: return 0; }
}
Val js_not(Val v) { return js_bool(!js_truthy(v)); }
Val js_nullish(Val v) { return js_bool(v.t == T_UNDEF || v.t == T_NULL); }
Val js_isUndef(Val v) { return js_bool(v.t == T_UNDEF); }
Val js_typeof(Val v) {
    static Val r[8]; const char *n[8] = {"undefined", "object", "boolean", "number", "string", "object", "symbol", "bigint"}; static Val fn;
    if (!r[0].t) { int i; for (i = 0; i < 8; i++) r[i] = S(n[i]); fn = S("function"); }
    MISSING(v);
    return IS_OBJ(v) && v.u.o->callable ? fn : r[v.t];
}
static int callable(Val f) { return IS_OBJ(f) && f.u.o->callable; }
Val js_n_prim(Val v, Val hint) {
    Val f, r; int i, text;
    if (!IS_OBJ(v)) return v;
    MISSING(v);
    f = js_get(v, to_primitive); FAIL;
    if (f.t != T_UNDEF && f.t != T_NULL) { r = js_call(f, v, 1, &hint); FAIL; return IS_OBJ(r) ? type_error("Cannot convert object to primitive value") : r; }
    text = is_text(hint.u.s, "string");
    for (i = 0; i < 2; i++) { f = js_get(v, S(text == (i == 0) ? "toString" : "valueOf")); FAIL; if (callable(f)) { r = js_call(f, v, 0, NULL); FAIL; if (!IS_OBJ(r)) return r; } }
    return type_error("Cannot convert object to primitive value");
}
static double to_num(Val v) {
    switch (v.t) {
        case T_NUM: return v.u.n; case T_STR: return parse(v.u.s); case T_BOOL: return v.u.b; case T_NULL: return 0;
        case T_SYM: type_error("Cannot convert a Symbol value to a number"); return NAN; case T_BIG: type_error("Cannot convert a BigInt value to a number"); return NAN;
        case T_OBJ: v = js_n_prim(v, S("number")); return js_failed ? NAN : to_num(v); default: return NAN;
    }
}
Val js_num_(Val v) { double d = to_num(v); FAIL; return js_num(d); }
Val js_str_(Val v) {
    switch (v.t) {
        case T_STR: return v; case T_NUM: return js_str(num_text(v.u.n)); case T_BOOL: return S(v.u.b ? "true" : "false"); case T_NULL: return S("null"); case T_BIG: return js_n_bigStr(v, js_num(10));
        case T_SYM: return type_error("Cannot convert a Symbol value to a string"); case T_OBJ: v = js_n_prim(v, S("string")); FAIL; return js_str_(v); default: return S("undefined");
    }
}
Val js_propkey(Val k) { if (k.t == T_STR || k.t == T_SYM) return k; if (IS_OBJ(k)) { k = js_n_prim(k, S("string")); FAIL; return js_propkey(k); } return js_str_(k); }
static Str *plain_text(Val v) { Val r; if (IS_OBJ(v)) return ascii("object"); if (v.t == T_SYM) return ascii("Symbol()"); r = js_str_(v); return v.t == T_STR ? join3("\"", r.u.s, "\"") : r.u.s; }
static Str *describe(Val k) { return k.t == T_SYM ? join3("Symbol(", k.u.y->text.t == T_STR ? k.u.y->text.u.s : ascii(""), ")") : k.t == T_STR ? k.u.s : plain_text(k); }

/* ---- operators ---- */
static int mixed(Val a, Val b) { if ((a.t == T_BIG) != (b.t == T_BIG)) { type_error("Cannot mix BigInt and other types, use explicit conversions"); return 1; } return 0; }
Val js_add(Val a, Val b) {
    double x, y;
    if (a.t == T_NUM && b.t == T_NUM) return js_num(a.u.n + b.u.n);
    a = js_n_prim(a, S("default")); FAIL; b = js_n_prim(b, S("default")); FAIL;
    if (a.t == T_STR || b.t == T_STR) { a = js_str_(a); FAIL; b = js_str_(b); FAIL; return js_str(concat(a.u.s, b.u.s)); }
    if (a.t == T_BIG && b.t == T_BIG) return big_val(big_add(a.u.g, b.u.g, 0));
    if (mixed(a, b)) return JS_UNDEF;
    x = to_num(a); FAIL; y = to_num(b); FAIL; return js_num(x + y);
}
static Val numeric(Val v) { v = js_n_prim(v, S("number")); FAIL; if (v.t == T_BIG) return v; return js_num_(v); }
static int32_t int32(double d) { if (d >= -2147483648.0 && d <= 2147483647.0) return (int32_t)d; if (d != d || isinf(d)) return 0; d = fmod(trunc(d), 4294967296.0); if (d < 0) d += 4294967296.0; return (int32_t)(uint32_t)d; }
/* V8 computes these alike on every system; a Python program gets those of the C library, as CPython does */
#define SYSTEM_MATH 0
double m_cbrt(double x); double m_sin(double x); double m_cos(double x); double m_tan(double x); double m_asin(double x); double m_acos(double x); double m_atan(double x); double m_sinh(double x); double m_cosh(double x); double m_tanh(double x); double m_asinh(double x); double m_acosh(double x); double m_atanh(double x); double m_exp(double x); double m_expm1(double x); double m_log(double x); double m_log2(double x); double m_log10(double x); double m_log1p(double x); double m_pow(double x, double y); double m_atan2(double y, double x);
static double v8_math(int id, double x) {
    switch (id) { case 3: return m_cbrt(x); case 4: return m_sin(x); case 5: return m_cos(x); case 6: return m_tan(x); case 7: return m_asin(x); case 8: return m_acos(x); case 9: return m_atan(x); case 10: return m_sinh(x); case 11: return m_cosh(x); case 12: return m_tanh(x); case 13: return m_asinh(x); case 14: return m_acosh(x); case 15: return m_atanh(x); case 16: return m_exp(x); case 17: return m_expm1(x); case 18: return m_log(x); case 19: return m_log2(x); case 20: return m_log10(x); case 21: return m_log1p(x); default: return x; }
}
Val js_n_pow(Val a, Val b) { double x = a.u.n, y = b.u.n; if (!SYSTEM_MATH) return js_num(m_pow(x, y)); return js_num(y != y || (fabs(x) == 1 && isinf(y)) ? NAN : pow(x, y)); }
static Val arith(int op, Val a, Val b) {
    double x, y; int32_t i, j; Big *r;
    a = numeric(a); FAIL; b = numeric(b); FAIL;
    if (mixed(a, b)) return JS_UNDEF;
    if (a.t == T_BIG) {
        Big *p = a.u.g, *q = b.u.g;
        if ((op == 2 || op == 3) && !q->n) return error3("RangeError", ascii("Division by zero"));
        switch (op) {
            case 0: return big_val(big_add(p, q, 1)); case 1: return big_val(big_mul(p, q)); case 2: return big_val(big_div(p, q, &r)); case 3: big_div(p, q, &r); return big_val(r);
            case 4: if (q->neg) return error3("RangeError", ascii("Exponent must be non-negative")); return big_val(big_pow(p, big_small(q)));
            case 8: case 9: { long long s = big_small(q); if (op == 9) s = -s; if (s >= 0) return big_val(big_mul(p, big_pow(big_int(2), s))); { Big *d = big_div(p, big_pow(big_int(2), -s), &r); return big_val(r->n && p->neg ? big_add(d, big_int(1), 1) : d); } }
            case 10: return type_error("BigInts have no unsigned right shift, use >> instead"); default: return big_val(big_bits(op, p, q));
        }
    }
    x = a.u.n; y = b.u.n; if (op == 4) return js_n_pow(a, b);
    if (op < 4) return js_num(op == 0 ? x - y : op == 1 ? x * y : op == 2 ? x / y : fmod(x, y));
    i = int32(x); j = int32(y);
    switch (op) { case 5: return js_num(i & j); case 6: return js_num(i | j); case 7: return js_num(i ^ j); case 8: return js_num((int32_t)((uint32_t)i << (j & 31))); case 9: return js_num(i >> (j & 31)); default: return js_num((uint32_t)i >> (j & 31)); }
}
Val js_sub(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n - b.u.n) : arith(0, a, b); }
Val js_mul(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n * b.u.n) : arith(1, a, b); }
Val js_div(Val a, Val b) { return arith(2, a, b); }
Val js_mod(Val a, Val b) { return arith(3, a, b); }
Val js_pow(Val a, Val b) { return arith(4, a, b); }
Val js_band(Val a, Val b) { return arith(5, a, b); }
Val js_bor(Val a, Val b) { return arith(6, a, b); }
Val js_bxor(Val a, Val b) { return arith(7, a, b); }
Val js_shl(Val a, Val b) { return arith(8, a, b); }
Val js_shr(Val a, Val b) { return arith(9, a, b); }
Val js_ushr(Val a, Val b) { return arith(10, a, b); }
Val js_neg(Val v) { v = numeric(v); FAIL; if (v.t == T_BIG) return big_val(big_add(big_int(0), v.u.g, 1)); return js_num(-v.u.n); }
Val js_bitnot(Val v) { v = numeric(v); FAIL; if (v.t == T_BIG) return big_val(big_add(big_int(-1), v.u.g, 1)); return js_num(~int32(v.u.n)); }
Val js_inc(Val v) { if (v.t == T_NUM) return js_num(v.u.n + 1); v = numeric(v); FAIL; return v.t == T_BIG ? big_val(big_add(v.u.g, big_int(1), 0)) : js_num(v.u.n + 1); }
Val js_dec(Val v) { if (v.t == T_NUM) return js_num(v.u.n - 1); v = numeric(v); FAIL; return v.t == T_BIG ? big_val(big_add(v.u.g, big_int(1), 1)) : js_num(v.u.n - 1); }
static int same(Val a, Val b) { if (a.t != b.t) return 0; switch (a.t) { case T_NUM: return a.u.n == b.u.n; case T_BOOL: return a.u.b == b.u.b; case T_STR: return same_str(a.u.s, b.u.s); case T_BIG: return !big_cmp(a.u.g, b.u.g); case T_OBJ: case T_SYM: return a.u.p == b.u.p; default: return 1; } }
Val js_seq(Val a, Val b) { return js_bool(same(a, b)); }
Val js_sne(Val a, Val b) { return js_bool(!same(a, b)); }
/* The exact order of a BigInt and a number: as a double, 2^53 + 1 would equal 2^53. 2 when there is none. */
static int big_vs(Big *a, double y) {
    char s[400]; double x;
    if (y != y) return 2;
    if (isinf(y)) return y > 0 ? -1 : 1;
    if (fabs(y) < 9007199254740992.0) { x = big_num(a); return x < y ? -1 : x > y; }
    snprintf(s, sizeof s, "%.0f", y); return big_cmp(a, big_text(ascii(s), 0, 10));
}
Val js_eq(Val a, Val b) {
    int p = a.t == T_UNDEF || a.t == T_NULL, q = b.t == T_UNDEF || b.t == T_NULL;
    if (p || q) { MISSING(a); MISSING(b); return js_bool(p && q); }
    if (a.t == b.t) return js_seq(a, b);
    if (IS_OBJ(a)) { a = js_n_prim(a, S("default")); FAIL; return js_eq(a, b); }
    if (IS_OBJ(b)) { b = js_n_prim(b, S("default")); FAIL; return js_eq(a, b); }
    if (a.t == T_SYM || b.t == T_SYM) return JS_FALSE;
    if (a.t == T_BIG) return js_bool(!big_vs(a.u.g, to_num(b)));
    if (b.t == T_BIG) return js_bool(!big_vs(b.u.g, to_num(a)));
    return js_bool(to_num(a) == to_num(b));
}
Val js_ne(Val a, Val b) { a = js_eq(a, b); return js_bool(!a.u.b); }
static int order(Val a, Val b) { /* 2 when the two have no order */
    double x, y; int i;
    if (a.t != T_NUM || b.t != T_NUM) {
        a = js_n_prim(a, S("number")); if (js_failed) return 2; b = js_n_prim(b, S("number")); if (js_failed) return 2;
        if (a.t == T_STR && b.t == T_STR) { Str *s = a.u.s, *t = b.u.s; for (i = 0; i < s->len && i < t->len; i++) if (s->d[i] != t->d[i]) return s->d[i] < t->d[i] ? -1 : 1; return s->len < t->len ? -1 : s->len > t->len; }
        if (a.t == T_BIG && b.t == T_BIG) return big_cmp(a.u.g, b.u.g);
    }
    if (a.t == T_BIG) { y = to_num(b); return js_failed ? 2 : big_vs(a.u.g, y); }
    if (b.t == T_BIG) { x = to_num(a); if (js_failed) return 2; i = big_vs(b.u.g, x); return i == 2 ? 2 : -i; }
    x = to_num(a); if (js_failed) return 2; y = to_num(b); if (js_failed) return 2;
    return x < y ? -1 : x > y ? 1 : x == y ? 0 : 2;
}
Val js_lt(Val a, Val b) { return js_bool(order(a, b) == -1); }
Val js_gt(Val a, Val b) { return js_bool(order(a, b) == 1); }
Val js_le(Val a, Val b) { int c = order(a, b); return js_bool(c == -1 || c == 0); }
Val js_ge(Val a, Val b) { int c = order(a, b); return js_bool(c == 1 || c == 0); }
static Val hook(const char *name, Val o, Val a, Val b, Val c) { Val v[5]; v[0] = S(name); v[1] = o; v[2] = a; v[3] = b; v[4] = c; return js_call(intrinsic("proxy"), JS_UNDEF, 5, v); }
Val js_instanceOf(Val v, Val c) {
    Val h, p;
    if (!IS_OBJ(c)) return type_error("Right-hand side of 'instanceof' is not an object");
    MISSING(c);
    h = js_get(c, has_instance); FAIL;
    if (h.t != T_UNDEF && h.t != T_NULL) { h = js_call(h, c, 1, &v); FAIL; return js_bool(js_truthy(h)); }
    if (!callable(c)) return type_error("Right-hand side of 'instanceof' is not callable");
    if (!IS_OBJ(v)) return JS_FALSE;
    p = js_get(c, js_str(s_prototype)); FAIL;
    if (!IS_OBJ(p)) return error3("TypeError", join3("Function has non-object prototype '", describe(p), "' in instanceof check"));
    for (v = js_n_proto(v); !js_failed && IS_OBJ(v); v = js_n_proto(v)) if (v.u.o == p.u.o) return JS_TRUE;
    FAIL; return JS_FALSE;
}

/* ---- properties ---- */
static int index_of(Val k) { /* the array index that a key names, or -1 */
    int i, r = 0; Str *s = k.u.s;
    if (k.t != T_STR || !s->len || s->len > 9 || (s->d[0] == '0' && s->len > 1)) return -1;
    for (i = 0; i < s->len; i++) { if (s->d[i] < '0' || s->d[i] > '9') return -1; r = r * 10 + s->d[i] - '0'; }
    return r;
}
static Prop *own(Obj *o, Val k, Prop *tmp) { /* tmp holds what is not stored as a property */
    if (o->kind == K_ARR) {
        int i = index_of(k);
        if (i >= 0) { if (i >= o->n || o->a[i].t == T_HOLE) return NULL; if (o->a[i].t == T_PROP) return (Prop *)o->a[i].u.p; tmp->k = k; tmp->v = o->a[i]; tmp->flags = o->elt ? 3 : 7; return tmp; }
        if (k.t == T_STR && same_str(k.u.s, s_length)) { tmp->k = k; tmp->v = js_num(o->n); tmp->flags = o->elt || o->length_fixed ? 0 : 1; return tmp; }
    }
    if (o->kind == K_FN && !o->ready && k.t == T_STR && same_str(k.u.s, s_prototype)) { Obj *p = new_obj(object_proto); o->ready = 1; put(p, js_str(s_constructor), js_obj_val(o), 5); put(o, js_str(s_prototype), js_obj_val(p), 1); }
    return find(o, k);
}
Val js_hasProp(Val k, Val v) {
    Obj *o; Prop t; Val r;
    if (!IS_OBJ(v)) return error3("TypeError", join3("Cannot use 'in' operator to search for '", describe(k), "' in a primitive"));
    k = js_propkey(k); FAIL;
    for (o = v.u.o; o; o = o->proto) { if (o->kind == K_MISSING) trap_text(o->name); if (o->kind == K_PROXY) { r = hook("has", js_obj_val(o), k, JS_UNDEF, JS_UNDEF); FAIL; return js_bool(js_truthy(r)); } if (own(o, k, &t)) return JS_TRUE; }
    return JS_FALSE;
}
Val js_n_getWith(Val from, Val k, Val self) {
    Obj *o; Prop t, *p;
    for (o = from.u.o; o; o = o->proto) {
        if (o->kind == K_PROXY) return hook("get", js_obj_val(o), k, self, JS_UNDEF);
        if (o->kind == K_MISSING) { if (k.t == T_SYM) return JS_UNDEF; if (is_text(k.u.s, "__esModule")) return JS_TRUE; return js_missing(js_str(concat(concat(o->name, ascii(".")), k.u.s))); }
        p = own(o, k, &t);
        if (p) { if (!(p->flags & 8)) return p->v; return IS_OBJ(p->v) ? js_call(p->v, self, 0, NULL) : JS_UNDEF; }
    }
    return JS_UNDEF;
}
static Str *one(int c) { static Str *r[256]; char16_t *d; Str *s; if (c < 256 && r[c]) return r[c]; s = new_str(1, &d); d[0] = (char16_t)c; if (c < 256) r[c] = s; return s; }
static Val read_error(const char *a, Val o, const char *b, Val k) { k = js_propkey(k); FAIL; return error3("TypeError", concat(concat(ascii(a), js_str_(o).u.s), join3(b, describe(k), "')"))); }
Val js_get(Val o, Val k) {
    if (k.t == T_NUM && k.u.n >= 0 && k.u.n < 2147483647) {
        int i = (int)k.u.n;
        if (i == k.u.n) { if (IS_OBJ(o)) { if (o.u.o->kind == K_ARR && i < o.u.o->n && o.u.o->a[i].t < T_HOLE) return o.u.o->a[i]; } else if (o.t == T_STR && i < o.u.s->len) return js_str(one(o.u.s->d[i])); }
    }
    if (o.t == T_UNDEF || o.t == T_NULL) return read_error("Cannot read properties of ", o, " (reading '", k);
    k = js_propkey(k); FAIL;
    if (IS_OBJ(o)) return js_n_getWith(o, k, o);
    if (o.t == T_STR && k.t == T_STR) { int i = index_of(k); if (same_str(k.u.s, s_length)) return js_num(o.u.s->len); if (i >= 0) return i < o.u.s->len ? js_str(one(o.u.s->d[i])) : JS_UNDEF; }
    return js_n_getWith(js_obj_val(proto_of(o)), k, o);
}
static Val coerce(int elt, Val v) {
    double d = to_num(v); int32_t i; FAIL; i = int32(d);
    switch (elt) { case 1: return js_num(i & 255); case 2: return js_num((int8_t)i); case 3: return js_num(d != d ? 0 : rint(d < 0 ? 0 : d > 255 ? 255 : d)); case 4: return js_num((int16_t)i); case 5: return js_num(i & 65535); case 6: return js_num(i); case 7: return js_num((uint32_t)i); case 8: return js_num((float)d); default: return js_num(d); }
}
static void resize(Obj *o, int n) { int i; if (n > o->acap) o->a = grow(o->a, o->n, &o->acap, n); for (i = o->n; i < n; i++) o->a[i] = JS_HOLE; o->n = n; }
static int create(Obj *o, Val k, Val v) {
    Prop *p;
    if (o->kind == K_ARR) {
        int i = index_of(k);
        if (i >= 0) {
            if (o->elt) { v = coerce(o->elt, v); if (!js_failed && i < o->n) o->a[i] = v; return 1; }
            if (i >= o->n) { if (o->fixed || o->length_fixed) return 0; if (i == o->n) { add(o, v); return 1; } if (i > o->n + 50000000) trap("an array with a huge hole"); resize(o, i + 1); } else if (o->a[i].t == T_HOLE && o->fixed) return 0;
            o->a[i] = v; return 1;
        }
        if (k.t == T_STR && same_str(k.u.s, s_length)) { double d = to_num(v); if (js_failed) return 1; if (!(d >= 0) || d != floor(d) || d > 4294967295.0) { error3("RangeError", ascii("Invalid array length")); return 1; } if (d > 200000000) trap("an array of a huge length"); if (o->length_fixed) return 0; resize(o, (int)d); return 1; }
    }
    p = find(o, k); if (!p && o->fixed) return 0;
    if (!p) p = place(o, k); p->v = v; p->set = JS_UNDEF; p->flags = 7; return 1;
}
Val js_n_setWith(Val from, Val k, Val v, Val self) {
    Obj *o; Prop t, *p; Val r;
    for (o = from.u.o; o; o = o->proto) {
        if (o->kind == K_PROXY) { r = hook("set", js_obj_val(o), k, v, self); FAIL; return js_bool(js_truthy(r)); }
        if (o->kind == K_MISSING) trap_text(o->name);
        p = own(o, k, &t); if (!p) continue;
        if (p->flags & 8) { if (!IS_OBJ(p->set)) return JS_FALSE; js_call(p->set, self, 1, &v); FAIL; return JS_TRUE; }
        if (!(p->flags & 1)) return JS_FALSE;
        if (p != &t && IS_OBJ(self) && o == self.u.o) { p->v = v; return JS_TRUE; }
        break;
    }
    if (!IS_OBJ(self)) return JS_FALSE;
    { int ok = create(self.u.o, k, v); FAIL; return js_bool(ok); }
}
Val js_set(Val o, Val k, Val v) {
    Val r; Prop t;
    if (IS_OBJ(o) && k.t == T_NUM && o.u.o->kind == K_ARR && k.u.n >= 0 && k.u.n < o.u.o->n && !o.u.o->length_fixed) { int i = (int)k.u.n; if (i == k.u.n && o.u.o->a[i].t < T_HOLE) { if (o.u.o->elt) { v = coerce(o.u.o->elt, v); FAIL; } o.u.o->a[i] = v; return JS_UNDEF; } }
    if (o.t == T_UNDEF || o.t == T_NULL) return read_error("Cannot set properties of ", o, " (setting '", k);
    k = js_propkey(k); FAIL;
    if (!IS_OBJ(o)) return JS_UNDEF;
    r = js_n_setWith(o, k, v, o); FAIL;
    if (!r.u.b) return error3("TypeError", own(o.u.o, k, &t) ? join3("Cannot assign to read only property '", describe(k), "' of object") : join3("Cannot add property ", describe(k), ", object is not extensible"));
    return JS_UNDEF;
}
Val js_put(Val o, Val k, Val v) { k = js_propkey(k); FAIL; put(o.u.o, k, v, 7); return JS_UNDEF; }
Val js_setProtoLit(Val o, Val p) { if (IS_OBJ(p)) o.u.o->proto = p.u.o; else if (p.t == T_NULL) o.u.o->proto = NULL; return JS_UNDEF; }
static Val half(Val o, Val k, Val f, int get) { Prop *p; k = js_propkey(k); FAIL; p = place(o.u.o, k); if (!(p->flags & 8)) { p->v = p->set = JS_UNDEF; p->flags = 14; } if (get) p->v = f; else p->set = f; return JS_UNDEF; }
Val js_defGet(Val o, Val k, Val f) { return half(o, k, f, 1); }
Val js_defSet(Val o, Val k, Val f) { return half(o, k, f, 0); }
static int remove_own(Val o, Val k) { Prop t, *p = own(o.u.o, k, &t); int i; if (!p) return 1; if (!(p->flags & 4)) return 0; if (o.u.o->kind == K_ARR && (i = index_of(k)) >= 0) o.u.o->a[i] = JS_HOLE; else drop(o.u.o, k); return 1; }
Val js_del(Val o, Val k) {
    if (o.t == T_UNDEF || o.t == T_NULL) return type_error("Cannot convert undefined or null to object");
    if (!IS_OBJ(o)) return JS_TRUE;
    k = js_propkey(k); FAIL;
    if (o.u.o->kind == K_PROXY) { k = hook("deleteProperty", o, k, JS_UNDEF, JS_UNDEF); FAIL; return js_bool(js_truthy(k)); }
    if (!remove_own(o, k)) return error3("TypeError", join3("Cannot delete property '", describe(k), "' of #<Object>"));
    return JS_TRUE;
}
Val js_n_del(Val o, Val k) { if (o.u.o->kind == K_PROXY) return js_del(o, k); return js_bool(remove_own(o, k)); }
static int unmapped(Str *s) { const char *p = " @UNMAPPED@ "; char b[64]; int i; if (s->len > 60) return 0; b[0] = ' '; for (i = 0; i < s->len; i++) b[i + 1] = s->d[i] < 128 && s->d[i] != ' ' ? (char)s->d[i] : '?'; b[i + 1] = ' '; b[i + 2] = 0; return strstr(p, b) != NULL; }
Val js_global(Val name) { Prop *p = find(global_object, name); if (p) return p->flags & 8 ? js_n_getWith(js_obj_val(global_object), name, js_obj_val(global_object)) : p->v; if (unmapped(name.u.s)) return js_missing(name); return error3("ReferenceError", concat(name.u.s, ascii(" is not defined"))); }
Val js_globalOr(Val name) { return find(global_object, name) || unmapped(name.u.s) ? js_global(name) : JS_UNDEF; }
Val js_setGlobal(Val name, Val v) { return js_set(js_obj_val(global_object), name, v); }
Val js_n_proto(Val o) { if (o.u.o->kind == K_PROXY) return hook("getPrototypeOf", o, JS_UNDEF, JS_UNDEF, JS_UNDEF); return o.u.o->proto ? js_obj_val(o.u.o->proto) : JS_NULL; }
Val js_n_setProto(Val o, Val p) { Obj *q; for (q = IS_OBJ(p) ? p.u.o : NULL; q; q = q->proto) if (q == o.u.o) return type_error("Cyclic __proto__ value"); o.u.o->proto = IS_OBJ(p) ? p.u.o : NULL; return JS_UNDEF; }
static int by_number(const void *a, const void *b) { int x = index_of(*(const Val *)a), y = index_of(*(const Val *)b); return x < y ? -1 : x > y; }
Val js_n_keys(Val v, Val mode) {
    Obj *o = v.u.o, *r = new_arr(8); int m = (int)mode.u.n, i, from, late = 0; Prop t;
    if (o->kind == K_MISSING) trap_text(o->name);
    if (o->kind == K_ARR && m != 2) { for (i = 0; i < o->n; i++) if (o->a[i].t != T_HOLE && (m == 1 || o->a[i].t != T_PROP || ((Prop *)o->a[i].u.p)->flags & 2)) add(r, index_key(i)); if (m == 1) add(r, js_str(s_length)); }
    if (m == 1) own(o, js_str(s_prototype), &t);
    from = r->n;
    for (i = 0; i < o->np; i++) if (o->props[i].k.t == T_STR && m != 2 && (m == 1 || o->props[i].flags & 2)) { if (index_of(o->props[i].k) >= 0) add(r, o->props[i].k); else late = 1; }
    if (r->n > from) qsort(r->a + from, (size_t)(r->n - from), sizeof(Val), by_number);
    if (late || m == 2) for (i = 0; i < o->np; i++) if (m == 2 ? o->props[i].k.t == T_SYM : o->props[i].k.t == T_STR && (m == 1 || o->props[i].flags & 2) && index_of(o->props[i].k) < 0) add(r, o->props[i].k);
    return js_obj_val(r);
}
Val js_forIn(Val o) {
    Obj *r = new_arr(8), *seen = new_obj(NULL); Val p, start; int i;
    if (o.t == T_UNDEF || o.t == T_NULL) return js_obj_val(r);
    start = js_n_box(o);
    for (p = start; !js_failed && IS_OBJ(p); p = js_n_proto(p)) {
        Obj *on, *all; MISSING(p);
        if (p.u.o->kind == K_PROXY) { on = js_call(js_get(js_global(S("Object")), S("keys")), JS_UNDEF, 1, &p).u.o; FAIL; for (i = 0; i < on->n; i++) if (!find(seen, on->a[i])) add(r, on->a[i]); break; }
        on = js_n_keys(p, js_num(0)).u.o; all = p.u.o == start.u.o || !p.u.o->proto ? on : js_n_keys(p, js_num(1)).u.o;
        for (i = 0; i < on->n; i++) if (!find(seen, on->a[i])) { add(r, on->a[i]); place(seen, on->a[i]); }
        for (i = 0; i < all->n; i++) place(seen, all->a[i]);
    }
    FAIL; return js_obj_val(r);
}
Val js_forNext(Val keys, Val at) { int i = (int)at.u.n; return i < keys.u.o->n ? keys.u.o->a[i] : JS_UNDEF; }

/* ---- calls ---- */
Val js_call(Val f, Val self, int n, Val *a) {
    Val r;
    if (IS_OBJ(f) && f.u.o->kind == K_FN) { if (depth > 10400) { depth -= 200; error3("RangeError", ascii("Maximum call stack size exceeded")); depth += 200; return JS_UNDEF; } depth++; r = f.u.o->code(f.u.o, self, n, a); depth--; return r; }
    MISSING(f);
    if (callable(f)) return hook("apply", f, self, js_arr(n, a), JS_UNDEF);
    return error3("TypeError", concat(plain_text(f), ascii(" is not a function")));
}
Val js_callm(Val o, Val k, int n, Val *a) { Val f = js_get(o, k); FAIL; MISSING(f); if (!callable(f)) { k = js_propkey(k); FAIL; return error3("TypeError", concat(describe(k), ascii(" is not a function"))); } return js_call(f, o, n, a); }
static Val construct(Val f, int n, Val *a, Val target) {
    Val p, r, self;
    MISSING(f);
    if (!callable(f)) return error3("TypeError", concat(plain_text(f), ascii(" is not a constructor")));
    if (f.u.o->kind == K_PROXY) { r = hook("construct", f, js_arr(n, a), target, JS_UNDEF); FAIL; return IS_OBJ(r) ? r : type_error("proxy [[Construct]] must return an object"); }
    p = js_get(target, js_str(s_prototype)); FAIL;
    self = js_obj_val(new_obj(IS_OBJ(p) ? p.u.o : object_proto)); r = js_call(f, self, n, a); FAIL; return IS_OBJ(r) ? r : self;
}
Val js_new(Val f, int n, Val *a) { return construct(f, n, a, f); }
Val js_n_construct(Val f, Val args, Val target) { return construct(f, args.u.o->n, args.u.o->a, target); }
Val js_n_apply(Val f, Val self, Val args) { Obj *o = args.u.o; int i; for (i = 0; i < o->n; i++) if (o->a[i].t >= T_HOLE) { Val c = js_arr(o->n, o->a); o = c.u.o; for (i = 0; i < o->n; i++) if (o->a[i].t == T_HOLE) o->a[i] = JS_UNDEF; break; } return js_call(f, self, o->n, o->a); }

/* ---- what the library in Prelude is built on ---- */
Val js_n_global(void) { return js_obj_val(global_object); }
Val js_n_objectProto(void) { return js_obj_val(object_proto); }
Val js_n_functionProto(void) { return js_obj_val(function_proto); }
Val js_n_arrayProto(void) { return js_obj_val(array_proto); }
Val js_n_missing(Val name) { return js_missing(name); }
Val js_n_trap(Val what) { return js_trap(what); }
Val js_n_propKey(Val k) { return js_propkey(k); }
Val js_n_intrinsic(Val name, Val v) {
    Str *s = name.u.s; put(names, name, v, 7);
    if (is_text(s, "string")) string_proto = v.u.o; else if (is_text(s, "number")) number_proto = v.u.o; else if (is_text(s, "boolean")) boolean_proto = v.u.o; else if (is_text(s, "symbol")) symbol_proto = v.u.o; else if (is_text(s, "bigint")) bigint_proto = v.u.o; else if (is_text(s, "@toPrimitive")) to_primitive = v; else if (is_text(s, "@hasInstance")) has_instance = v;
    return JS_UNDEF;
}
Val js_n_objNew(Val p) { return js_obj_val(new_obj(IS_OBJ(p) ? p.u.o : NULL)); }
Val js_n_getOwn(Val o, Val k) {
    Prop t, *p; Val a[6];
    MISSING(o); p = own(o.u.o, k, &t); if (!p) return JS_UNDEF;
    a[0] = p->flags & 8 ? JS_UNDEF : p->v; a[1] = js_bool(!(p->flags & 8) && p->flags & 1); a[2] = js_bool(p->flags & 2); a[3] = js_bool(p->flags & 4); a[4] = p->v; a[5] = p->set;
    return js_arr(p->flags & 8 ? 6 : 4, a);
}
static Val define(Val o, Val k, Val v, Val set, int flags) {
    Obj *a = o.u.o; int i; Prop *p;
    if (a->kind == K_FN && k.t == T_STR && same_str(k.u.s, s_prototype)) a->ready = 1;
    if (a->kind == K_ARR) {
        i = index_of(k);
        if (i >= 0) { if (i >= a->n) resize(a, i + 1); if (flags == 7) a->a[i] = v; else { p = (Prop *)take(sizeof(Prop)); p->k = k; p->v = v; p->set = set; p->flags = (uint8_t)flags; a->a[i].t = T_PROP; a->a[i].u.p = p; } return JS_UNDEF; }
        if (k.t == T_STR && same_str(k.u.s, s_length)) { if (to_num(v) != a->n) create(a, k, v); if (!(flags & 1)) a->length_fixed = 1; return JS_UNDEF; }
    }
    p = place(a, k); p->v = v; p->set = set; p->flags = (uint8_t)flags; return JS_UNDEF;
}
Val js_n_define(Val o, Val k, Val v, Val flags) { return define(o, k, v, JS_UNDEF, (int)flags.u.n); }
Val js_n_defineAcc(Val o, Val k, Val get, Val set, Val flags) { return define(o, k, get, set, (int)flags.u.n | 8); }
Val js_n_ext(Val o) { return js_bool(!o.u.o->fixed); }
Val js_n_noExt(Val o) { o.u.o->fixed = 1; return JS_UNDEF; }
Val js_n_cls(Val o) { return IS_OBJ(o) ? js_str(o.u.o->cls) : S(""); }
Val js_n_setCls(Val o, Val s) { o.u.o->cls = s.u.s; return JS_UNDEF; }
Val js_n_slot(Val o) { return IS_OBJ(o) ? o.u.o->slot : JS_UNDEF; }
Val js_n_setSlot(Val o, Val v) { o.u.o->slot = v; return JS_UNDEF; }
Val js_n_isObj(Val v) { return js_bool(IS_OBJ(v)); }
Val js_n_isArr(Val v) { return js_bool(IS_OBJ(v) && v.u.o->kind == K_ARR && !v.u.o->elt); }
Val js_n_elt(Val v) { return js_num(IS_OBJ(v) ? v.u.o->elt : 0); }
Val js_n_typed(Val kind, Val n) { int i, m = (int)n.u.n; Obj *o = new_arr(m); for (i = 0; i < m; i++) o->a[i] = js_num(0); o->n = m; o->elt = (uint8_t)kind.u.n; o->cls = ascii("Typed"); return js_obj_val(o); }
Val js_n_isProxy(Val v) { return js_bool(IS_OBJ(v) && v.u.o->kind == K_PROXY); }
Val js_n_proxy(Val slot, Val c) { Obj *o = new_obj(NULL); o->kind = K_PROXY; o->callable = (uint8_t)c.u.b; if (c.u.b) o->cls = ascii("Function"); o->slot = slot; return js_obj_val(o); }
Val js_n_slice(Val v, Val a, Val b) {
    int i = (int)a.u.n, j = (int)b.u.n; Obj *s = v.u.o, *r;
    if (s->kind != K_ARR) { r = new_arr(j > i ? j - i : 0); for (; i < j; i++) { add(r, js_get(v, js_num(i))); FAIL; } return js_obj_val(r); }
    if (j > s->n) j = s->n;
    r = new_arr(j > i ? j - i : 0);
    for (; i < j; i++) { if (s->a[i].t == T_PROP) { add(r, js_get(v, index_key(i))); FAIL; } else r->a[r->n++] = s->a[i]; }
    return js_obj_val(r);
}
Val js_n_splice(Val v, Val at, Val del, Val items) {
    Obj *s = v.u.o, *t = items.u.o; int i = (int)at.u.n, d = (int)del.u.n, m; Val gone;
    if (s->kind != K_ARR) return trap("splice of an object that is not an array");
    if (s->fixed || s->length_fixed) return type_error("Cannot add/remove sealed array elements");
    if (d > s->n - i) d = s->n - i;
    m = s->n - d + t->n; gone = js_arr(d, s->a + i);
    if (m > s->acap) s->a = grow(s->a, s->n, &s->acap, m);
    if (s->n - i - d) memmove(s->a + i + t->n, s->a + i + d, sizeof(Val) * (size_t)(s->n - i - d));
    if (t->n) memcpy(s->a + i, t->a, sizeof(Val) * (size_t)t->n);
    s->n = m; return gone;
}
Val js_n_sub(Val s, Val a, Val b) { int i = (int)a.u.n, j = (int)b.u.n; return js_str(j == i + 1 ? one(s.u.s->d[i]) : cut(s.u.s, i, j)); }
Val js_n_code(Val s, Val i) { return js_num(s.u.s->d[(int)i.u.n]); }
Val js_n_index(Val v, Val w, Val at) { Str *s = v.u.s, *t = w.u.s; int i; for (i = (int)at.u.n; i + t->len <= s->len; i++) if (!t->len || (s->d[i] == t->d[0] && !memcmp(s->d + i, t->d, sizeof(char16_t) * (size_t)t->len))) return js_num(i); return js_num(-1); }
Val js_n_fromCodes(Val v) { Obj *a = v.u.o; char16_t *d; Str *s = new_str(a->n, &d); int i; for (i = 0; i < a->n; i++) { d[i] = (char16_t)int32(to_num(a->a[i])); FAIL; } return js_str(s); }
/* The case of letters by Unicode 16, taken from the tables of Node 22. */
static const int UPPER[] = { /* first, last, step (0: one letter) and what to add, for each run of letters */
    0x61, 0x7a, 1, -0x20, 0xb5, 0xb5, 0, 0x2e7, 0xe0, 0xf6, 1, -0x20, 0xf8, 0xfe, 1, -0x20, 0xff, 0xff, 0, 0x79, 0x101, 0x12f, 2, -1, 0x131, 0x131, 0, -0xe8, 0x133, 0x137, 2,
    -1, 0x13a, 0x148, 2, -1, 0x14b, 0x177, 2, -1, 0x17a, 0x17e, 2, -1, 0x17f, 0x17f, 0, -0x12c, 0x180, 0x180, 0, 0xc3, 0x183, 0x185, 2, -1, 0x188, 0x188, 0, -1, 0x18c, 0x18c,
    0, -1, 0x192, 0x192, 0, -1, 0x195, 0x195, 0, 0x61, 0x199, 0x199, 0, -1, 0x19a, 0x19a, 0, 0xa3, 0x19b, 0x19b, 0, 0xa641, 0x19e, 0x19e, 0, 0x82, 0x1a1, 0x1a5, 2, -1, 0x1a8,
    0x1a8, 0, -1, 0x1ad, 0x1ad, 0, -1, 0x1b0, 0x1b0, 0, -1, 0x1b4, 0x1b6, 2, -1, 0x1b9, 0x1b9, 0, -1, 0x1bd, 0x1bd, 0, -1, 0x1bf, 0x1bf, 0, 0x38, 0x1c5, 0x1c5, 0, -1, 0x1c6,
    0x1c6, 0, -2, 0x1c8, 0x1c8, 0, -1, 0x1c9, 0x1c9, 0, -2, 0x1cb, 0x1cb, 0, -1, 0x1cc, 0x1cc, 0, -2, 0x1ce, 0x1dc, 2, -1, 0x1dd, 0x1dd, 0, -0x4f, 0x1df, 0x1ef, 2, -1, 0x1f2,
    0x1f2, 0, -1, 0x1f3, 0x1f3, 0, -2, 0x1f5, 0x1f5, 0, -1, 0x1f9, 0x21f, 2, -1, 0x223, 0x233, 2, -1, 0x23c, 0x23c, 0, -1, 0x23f, 0x240, 1, 0x2a3f, 0x242, 0x242, 0, -1, 0x247,
    0x24f, 2, -1, 0x250, 0x250, 0, 0x2a1f, 0x251, 0x251, 0, 0x2a1c, 0x252, 0x252, 0, 0x2a1e, 0x253, 0x253, 0, -0xd2, 0x254, 0x254, 0, -0xce, 0x256, 0x257, 1, -0xcd, 0x259,
    0x259, 0, -0xca, 0x25b, 0x25b, 0, -0xcb, 0x25c, 0x25c, 0, 0xa54f, 0x260, 0x260, 0, -0xcd, 0x261, 0x261, 0, 0xa54b, 0x263, 0x263, 0, -0xcf, 0x264, 0x264, 0, 0xa567, 0x265,
    0x265, 0, 0xa528, 0x266, 0x266, 0, 0xa544, 0x268, 0x268, 0, -0xd1, 0x269, 0x269, 0, -0xd3, 0x26a, 0x26a, 0, 0xa544, 0x26b, 0x26b, 0, 0x29f7, 0x26c, 0x26c, 0, 0xa541,
    0x26f, 0x26f, 0, -0xd3, 0x271, 0x271, 0, 0x29fd, 0x272, 0x272, 0, -0xd5, 0x275, 0x275, 0, -0xd6, 0x27d, 0x27d, 0, 0x29e7, 0x280, 0x280, 0, -0xda, 0x282, 0x282, 0, 0xa543,
    0x283, 0x283, 0, -0xda, 0x287, 0x287, 0, 0xa52a, 0x288, 0x288, 0, -0xda, 0x289, 0x289, 0, -0x45, 0x28a, 0x28b, 1, -0xd9, 0x28c, 0x28c, 0, -0x47, 0x292, 0x292, 0, -0xdb,
    0x29d, 0x29d, 0, 0xa515, 0x29e, 0x29e, 0, 0xa512, 0x345, 0x345, 0, 0x54, 0x371, 0x373, 2, -1, 0x377, 0x377, 0, -1, 0x37b, 0x37d, 1, 0x82, 0x3ac, 0x3ac, 0, -0x26, 0x3ad,
    0x3af, 1, -0x25, 0x3b1, 0x3c1, 1, -0x20, 0x3c2, 0x3c2, 0, -0x1f, 0x3c3, 0x3cb, 1, -0x20, 0x3cc, 0x3cc, 0, -0x40, 0x3cd, 0x3ce, 1, -0x3f, 0x3d0, 0x3d0, 0, -0x3e, 0x3d1,
    0x3d1, 0, -0x39, 0x3d5, 0x3d5, 0, -0x2f, 0x3d6, 0x3d6, 0, -0x36, 0x3d7, 0x3d7, 0, -8, 0x3d9, 0x3ef, 2, -1, 0x3f0, 0x3f0, 0, -0x56, 0x3f1, 0x3f1, 0, -0x50, 0x3f2, 0x3f2, 0,
    7, 0x3f3, 0x3f3, 0, -0x74, 0x3f5, 0x3f5, 0, -0x60, 0x3f8, 0x3f8, 0, -1, 0x3fb, 0x3fb, 0, -1, 0x430, 0x44f, 1, -0x20, 0x450, 0x45f, 1, -0x50, 0x461, 0x481, 2, -1, 0x48b,
    0x4bf, 2, -1, 0x4c2, 0x4ce, 2, -1, 0x4cf, 0x4cf, 0, -0xf, 0x4d1, 0x52f, 2, -1, 0x561, 0x586, 1, -0x30, 0x10d0, 0x10fa, 1, 0xbc0, 0x10fd, 0x10ff, 1, 0xbc0, 0x13f8, 0x13fd,
    1, -8, 0x1c80, 0x1c80, 0, -0x186e, 0x1c81, 0x1c81, 0, -0x186d, 0x1c82, 0x1c82, 0, -0x1864, 0x1c83, 0x1c84, 1, -0x1862, 0x1c85, 0x1c85, 0, -0x1863, 0x1c86, 0x1c86, 0,
    -0x185c, 0x1c87, 0x1c87, 0, -0x1825, 0x1c88, 0x1c88, 0, 0x89c2, 0x1c8a, 0x1c8a, 0, -1, 0x1d79, 0x1d79, 0, 0x8a04, 0x1d7d, 0x1d7d, 0, 0xee6, 0x1d8e, 0x1d8e, 0, 0x8a38,
    0x1e01, 0x1e95, 2, -1, 0x1e9b, 0x1e9b, 0, -0x3b, 0x1ea1, 0x1eff, 2, -1, 0x1f00, 0x1f07, 1, 8, 0x1f10, 0x1f15, 1, 8, 0x1f20, 0x1f27, 1, 8, 0x1f30, 0x1f37, 1, 8, 0x1f40,
    0x1f45, 1, 8, 0x1f51, 0x1f57, 2, 8, 0x1f60, 0x1f67, 1, 8, 0x1f70, 0x1f71, 1, 0x4a, 0x1f72, 0x1f75, 1, 0x56, 0x1f76, 0x1f77, 1, 0x64, 0x1f78, 0x1f79, 1, 0x80, 0x1f7a,
    0x1f7b, 1, 0x70, 0x1f7c, 0x1f7d, 1, 0x7e, 0x1fb0, 0x1fb1, 1, 8, 0x1fbe, 0x1fbe, 0, -0x1c25, 0x1fd0, 0x1fd1, 1, 8, 0x1fe0, 0x1fe1, 1, 8, 0x1fe5, 0x1fe5, 0, 7, 0x214e,
    0x214e, 0, -0x1c, 0x2170, 0x217f, 1, -0x10, 0x2184, 0x2184, 0, -1, 0x24d0, 0x24e9, 1, -0x1a, 0x2c30, 0x2c5f, 1, -0x30, 0x2c61, 0x2c61, 0, -1, 0x2c65, 0x2c65, 0, -0x2a2b,
    0x2c66, 0x2c66, 0, -0x2a28, 0x2c68, 0x2c6c, 2, -1, 0x2c73, 0x2c73, 0, -1, 0x2c76, 0x2c76, 0, -1, 0x2c81, 0x2ce3, 2, -1, 0x2cec, 0x2cee, 2, -1, 0x2cf3, 0x2cf3, 0, -1,
    0x2d00, 0x2d25, 1, -0x1c60, 0x2d27, 0x2d27, 0, -0x1c60, 0x2d2d, 0x2d2d, 0, -0x1c60, 0xa641, 0xa66d, 2, -1, 0xa681, 0xa69b, 2, -1, 0xa723, 0xa72f, 2, -1, 0xa733, 0xa76f, 2,
    -1, 0xa77a, 0xa77c, 2, -1, 0xa77f, 0xa787, 2, -1, 0xa78c, 0xa78c, 0, -1, 0xa791, 0xa793, 2, -1, 0xa794, 0xa794, 0, 0x30, 0xa797, 0xa7a9, 2, -1, 0xa7b5, 0xa7c3, 2, -1,
    0xa7c8, 0xa7ca, 2, -1, 0xa7cd, 0xa7cd, 0, -1, 0xa7d1, 0xa7d1, 0, -1, 0xa7d7, 0xa7db, 2, -1, 0xa7f6, 0xa7f6, 0, -1, 0xab53, 0xab53, 0, -0x3a0, 0xab70, 0xabbf, 1, -0x97d0,
    0xff41, 0xff5a, 1, -0x20, 0x10428, 0x1044f, 1, -0x28, 0x104d8, 0x104fb, 1, -0x28, 0x10597, 0x105a1, 1, -0x27, 0x105a3, 0x105b1, 1, -0x27, 0x105b3, 0x105b9, 1, -0x27,
    0x105bb, 0x105bc, 1, -0x27, 0x10cc0, 0x10cf2, 1, -0x40, 0x10d70, 0x10d85, 1, -0x20, 0x118c0, 0x118df, 1, -0x20, 0x16e60, 0x16e7f, 1, -0x20, 0x1e922, 0x1e943, 1, -0x22
};
static const int LOWER[] = {
    0x41, 0x5a, 1, 0x20, 0xc0, 0xd6, 1, 0x20, 0xd8, 0xde, 1, 0x20, 0x100, 0x12e, 2, 1, 0x132, 0x136, 2, 1, 0x139, 0x147, 2, 1, 0x14a, 0x176, 2, 1, 0x178, 0x178, 0, -0x79,
    0x179, 0x17d, 2, 1, 0x181, 0x181, 0, 0xd2, 0x182, 0x184, 2, 1, 0x186, 0x186, 0, 0xce, 0x187, 0x187, 0, 1, 0x189, 0x18a, 1, 0xcd, 0x18b, 0x18b, 0, 1, 0x18e, 0x18e, 0, 0x4f,
    0x18f, 0x18f, 0, 0xca, 0x190, 0x190, 0, 0xcb, 0x191, 0x191, 0, 1, 0x193, 0x193, 0, 0xcd, 0x194, 0x194, 0, 0xcf, 0x196, 0x196, 0, 0xd3, 0x197, 0x197, 0, 0xd1, 0x198, 0x198,
    0, 1, 0x19c, 0x19c, 0, 0xd3, 0x19d, 0x19d, 0, 0xd5, 0x19f, 0x19f, 0, 0xd6, 0x1a0, 0x1a4, 2, 1, 0x1a6, 0x1a6, 0, 0xda, 0x1a7, 0x1a7, 0, 1, 0x1a9, 0x1a9, 0, 0xda, 0x1ac,
    0x1ac, 0, 1, 0x1ae, 0x1ae, 0, 0xda, 0x1af, 0x1af, 0, 1, 0x1b1, 0x1b2, 1, 0xd9, 0x1b3, 0x1b5, 2, 1, 0x1b7, 0x1b7, 0, 0xdb, 0x1b8, 0x1b8, 0, 1, 0x1bc, 0x1bc, 0, 1, 0x1c4,
    0x1c4, 0, 2, 0x1c5, 0x1c5, 0, 1, 0x1c7, 0x1c7, 0, 2, 0x1c8, 0x1c8, 0, 1, 0x1ca, 0x1ca, 0, 2, 0x1cb, 0x1db, 2, 1, 0x1de, 0x1ee, 2, 1, 0x1f1, 0x1f1, 0, 2, 0x1f2, 0x1f4, 2,
    1, 0x1f6, 0x1f6, 0, -0x61, 0x1f7, 0x1f7, 0, -0x38, 0x1f8, 0x21e, 2, 1, 0x220, 0x220, 0, -0x82, 0x222, 0x232, 2, 1, 0x23a, 0x23a, 0, 0x2a2b, 0x23b, 0x23b, 0, 1, 0x23d,
    0x23d, 0, -0xa3, 0x23e, 0x23e, 0, 0x2a28, 0x241, 0x241, 0, 1, 0x243, 0x243, 0, -0xc3, 0x244, 0x244, 0, 0x45, 0x245, 0x245, 0, 0x47, 0x246, 0x24e, 2, 1, 0x370, 0x372, 2, 1,
    0x376, 0x376, 0, 1, 0x37f, 0x37f, 0, 0x74, 0x386, 0x386, 0, 0x26, 0x388, 0x38a, 1, 0x25, 0x38c, 0x38c, 0, 0x40, 0x38e, 0x38f, 1, 0x3f, 0x391, 0x3a1, 1, 0x20, 0x3a3, 0x3ab,
    1, 0x20, 0x3cf, 0x3cf, 0, 8, 0x3d8, 0x3ee, 2, 1, 0x3f4, 0x3f4, 0, -0x3c, 0x3f7, 0x3f7, 0, 1, 0x3f9, 0x3f9, 0, -7, 0x3fa, 0x3fa, 0, 1, 0x3fd, 0x3ff, 1, -0x82, 0x400, 0x40f,
    1, 0x50, 0x410, 0x42f, 1, 0x20, 0x460, 0x480, 2, 1, 0x48a, 0x4be, 2, 1, 0x4c0, 0x4c0, 0, 0xf, 0x4c1, 0x4cd, 2, 1, 0x4d0, 0x52e, 2, 1, 0x531, 0x556, 1, 0x30, 0x10a0,
    0x10c5, 1, 0x1c60, 0x10c7, 0x10c7, 0, 0x1c60, 0x10cd, 0x10cd, 0, 0x1c60, 0x13a0, 0x13ef, 1, 0x97d0, 0x13f0, 0x13f5, 1, 8, 0x1c89, 0x1c89, 0, 1, 0x1c90, 0x1cba, 1, -0xbc0,
    0x1cbd, 0x1cbf, 1, -0xbc0, 0x1e00, 0x1e94, 2, 1, 0x1e9e, 0x1e9e, 0, -0x1dbf, 0x1ea0, 0x1efe, 2, 1, 0x1f08, 0x1f0f, 1, -8, 0x1f18, 0x1f1d, 1, -8, 0x1f28, 0x1f2f, 1, -8,
    0x1f38, 0x1f3f, 1, -8, 0x1f48, 0x1f4d, 1, -8, 0x1f59, 0x1f5f, 2, -8, 0x1f68, 0x1f6f, 1, -8, 0x1f88, 0x1f8f, 1, -8, 0x1f98, 0x1f9f, 1, -8, 0x1fa8, 0x1faf, 1, -8, 0x1fb8,
    0x1fb9, 1, -8, 0x1fba, 0x1fbb, 1, -0x4a, 0x1fbc, 0x1fbc, 0, -9, 0x1fc8, 0x1fcb, 1, -0x56, 0x1fcc, 0x1fcc, 0, -9, 0x1fd8, 0x1fd9, 1, -8, 0x1fda, 0x1fdb, 1, -0x64, 0x1fe8,
    0x1fe9, 1, -8, 0x1fea, 0x1feb, 1, -0x70, 0x1fec, 0x1fec, 0, -7, 0x1ff8, 0x1ff9, 1, -0x80, 0x1ffa, 0x1ffb, 1, -0x7e, 0x1ffc, 0x1ffc, 0, -9, 0x2126, 0x2126, 0, -0x1d5d,
    0x212a, 0x212a, 0, -0x20bf, 0x212b, 0x212b, 0, -0x2046, 0x2132, 0x2132, 0, 0x1c, 0x2160, 0x216f, 1, 0x10, 0x2183, 0x2183, 0, 1, 0x24b6, 0x24cf, 1, 0x1a, 0x2c00, 0x2c2f, 1,
    0x30, 0x2c60, 0x2c60, 0, 1, 0x2c62, 0x2c62, 0, -0x29f7, 0x2c63, 0x2c63, 0, -0xee6, 0x2c64, 0x2c64, 0, -0x29e7, 0x2c67, 0x2c6b, 2, 1, 0x2c6d, 0x2c6d, 0, -0x2a1c, 0x2c6e,
    0x2c6e, 0, -0x29fd, 0x2c6f, 0x2c6f, 0, -0x2a1f, 0x2c70, 0x2c70, 0, -0x2a1e, 0x2c72, 0x2c72, 0, 1, 0x2c75, 0x2c75, 0, 1, 0x2c7e, 0x2c7f, 1, -0x2a3f, 0x2c80, 0x2ce2, 2, 1,
    0x2ceb, 0x2ced, 2, 1, 0x2cf2, 0x2cf2, 0, 1, 0xa640, 0xa66c, 2, 1, 0xa680, 0xa69a, 2, 1, 0xa722, 0xa72e, 2, 1, 0xa732, 0xa76e, 2, 1, 0xa779, 0xa77b, 2, 1, 0xa77d, 0xa77d,
    0, -0x8a04, 0xa77e, 0xa786, 2, 1, 0xa78b, 0xa78b, 0, 1, 0xa78d, 0xa78d, 0, -0xa528, 0xa790, 0xa792, 2, 1, 0xa796, 0xa7a8, 2, 1, 0xa7aa, 0xa7aa, 0, -0xa544, 0xa7ab, 0xa7ab,
    0, -0xa54f, 0xa7ac, 0xa7ac, 0, -0xa54b, 0xa7ad, 0xa7ad, 0, -0xa541, 0xa7ae, 0xa7ae, 0, -0xa544, 0xa7b0, 0xa7b0, 0, -0xa512, 0xa7b1, 0xa7b1, 0, -0xa52a, 0xa7b2, 0xa7b2, 0,
    -0xa515, 0xa7b3, 0xa7b3, 0, 0x3a0, 0xa7b4, 0xa7c2, 2, 1, 0xa7c4, 0xa7c4, 0, -0x30, 0xa7c5, 0xa7c5, 0, -0xa543, 0xa7c6, 0xa7c6, 0, -0x8a38, 0xa7c7, 0xa7c9, 2, 1, 0xa7cb,
    0xa7cb, 0, -0xa567, 0xa7cc, 0xa7cc, 0, 1, 0xa7d0, 0xa7d0, 0, 1, 0xa7d6, 0xa7da, 2, 1, 0xa7dc, 0xa7dc, 0, -0xa641, 0xa7f5, 0xa7f5, 0, 1, 0xff21, 0xff3a, 1, 0x20, 0x10400,
    0x10427, 1, 0x28, 0x104b0, 0x104d3, 1, 0x28, 0x10570, 0x1057a, 1, 0x27, 0x1057c, 0x1058a, 1, 0x27, 0x1058c, 0x10592, 1, 0x27, 0x10594, 0x10595, 1, 0x27, 0x10c80, 0x10cb2,
    1, 0x40, 0x10d50, 0x10d65, 1, 0x20, 0x118a0, 0x118bf, 1, 0x20, 0x16e40, 0x16e5f, 1, 0x20, 0x1e900, 0x1e921, 1, 0x22
};
static const int LONG_UPPER[] = { /* a letter and the two or three it becomes */
    0xdf, 0x53, 0x53, 0, 0x149, 0x2bc, 0x4e, 0, 0x1f0, 0x4a, 0x30c, 0, 0x390, 0x399, 0x308, 0x301, 0x3b0, 0x3a5, 0x308, 0x301, 0x587, 0x535, 0x552, 0, 0x1e96, 0x48, 0x331, 0,
    0x1e97, 0x54, 0x308, 0, 0x1e98, 0x57, 0x30a, 0, 0x1e99, 0x59, 0x30a, 0, 0x1e9a, 0x41, 0x2be, 0, 0x1f50, 0x3a5, 0x313, 0, 0x1f52, 0x3a5, 0x313, 0x300, 0x1f54, 0x3a5, 0x313,
    0x301, 0x1f56, 0x3a5, 0x313, 0x342, 0x1f80, 0x1f08, 0x399, 0, 0x1f81, 0x1f09, 0x399, 0, 0x1f82, 0x1f0a, 0x399, 0, 0x1f83, 0x1f0b, 0x399, 0, 0x1f84, 0x1f0c, 0x399, 0,
    0x1f85, 0x1f0d, 0x399, 0, 0x1f86, 0x1f0e, 0x399, 0, 0x1f87, 0x1f0f, 0x399, 0, 0x1f88, 0x1f08, 0x399, 0, 0x1f89, 0x1f09, 0x399, 0, 0x1f8a, 0x1f0a, 0x399, 0, 0x1f8b, 0x1f0b,
    0x399, 0, 0x1f8c, 0x1f0c, 0x399, 0, 0x1f8d, 0x1f0d, 0x399, 0, 0x1f8e, 0x1f0e, 0x399, 0, 0x1f8f, 0x1f0f, 0x399, 0, 0x1f90, 0x1f28, 0x399, 0, 0x1f91, 0x1f29, 0x399, 0,
    0x1f92, 0x1f2a, 0x399, 0, 0x1f93, 0x1f2b, 0x399, 0, 0x1f94, 0x1f2c, 0x399, 0, 0x1f95, 0x1f2d, 0x399, 0, 0x1f96, 0x1f2e, 0x399, 0, 0x1f97, 0x1f2f, 0x399, 0, 0x1f98, 0x1f28,
    0x399, 0, 0x1f99, 0x1f29, 0x399, 0, 0x1f9a, 0x1f2a, 0x399, 0, 0x1f9b, 0x1f2b, 0x399, 0, 0x1f9c, 0x1f2c, 0x399, 0, 0x1f9d, 0x1f2d, 0x399, 0, 0x1f9e, 0x1f2e, 0x399, 0,
    0x1f9f, 0x1f2f, 0x399, 0, 0x1fa0, 0x1f68, 0x399, 0, 0x1fa1, 0x1f69, 0x399, 0, 0x1fa2, 0x1f6a, 0x399, 0, 0x1fa3, 0x1f6b, 0x399, 0, 0x1fa4, 0x1f6c, 0x399, 0, 0x1fa5, 0x1f6d,
    0x399, 0, 0x1fa6, 0x1f6e, 0x399, 0, 0x1fa7, 0x1f6f, 0x399, 0, 0x1fa8, 0x1f68, 0x399, 0, 0x1fa9, 0x1f69, 0x399, 0, 0x1faa, 0x1f6a, 0x399, 0, 0x1fab, 0x1f6b, 0x399, 0,
    0x1fac, 0x1f6c, 0x399, 0, 0x1fad, 0x1f6d, 0x399, 0, 0x1fae, 0x1f6e, 0x399, 0, 0x1faf, 0x1f6f, 0x399, 0, 0x1fb2, 0x1fba, 0x399, 0, 0x1fb3, 0x391, 0x399, 0, 0x1fb4, 0x386,
    0x399, 0, 0x1fb6, 0x391, 0x342, 0, 0x1fb7, 0x391, 0x342, 0x399, 0x1fbc, 0x391, 0x399, 0, 0x1fc2, 0x1fca, 0x399, 0, 0x1fc3, 0x397, 0x399, 0, 0x1fc4, 0x389, 0x399, 0,
    0x1fc6, 0x397, 0x342, 0, 0x1fc7, 0x397, 0x342, 0x399, 0x1fcc, 0x397, 0x399, 0, 0x1fd2, 0x399, 0x308, 0x300, 0x1fd3, 0x399, 0x308, 0x301, 0x1fd6, 0x399, 0x342, 0, 0x1fd7,
    0x399, 0x308, 0x342, 0x1fe2, 0x3a5, 0x308, 0x300, 0x1fe3, 0x3a5, 0x308, 0x301, 0x1fe4, 0x3a1, 0x313, 0, 0x1fe6, 0x3a5, 0x342, 0, 0x1fe7, 0x3a5, 0x308, 0x342, 0x1ff2,
    0x1ffa, 0x399, 0, 0x1ff3, 0x3a9, 0x399, 0, 0x1ff4, 0x38f, 0x399, 0, 0x1ff6, 0x3a9, 0x342, 0, 0x1ff7, 0x3a9, 0x342, 0x399, 0x1ffc, 0x3a9, 0x399, 0, 0xfb00, 0x46, 0x46, 0,
    0xfb01, 0x46, 0x49, 0, 0xfb02, 0x46, 0x4c, 0, 0xfb03, 0x46, 0x46, 0x49, 0xfb04, 0x46, 0x46, 0x4c, 0xfb05, 0x53, 0x54, 0, 0xfb06, 0x53, 0x54, 0, 0xfb13, 0x544, 0x546, 0,
    0xfb14, 0x544, 0x535, 0, 0xfb15, 0x544, 0x53b, 0, 0xfb16, 0x54e, 0x546, 0, 0xfb17, 0x544, 0x53d, 0
};
static const int CASED[] = { /* first and last */
    0x41, 0x5a, 0x61, 0x7a, 0xaa, 0xaa, 0xb5, 0xb5, 0xba, 0xba, 0xc0, 0xd6, 0xd8, 0xf6, 0xf8, 0x1ba, 0x1bc, 0x1bf, 0x1c4, 0x293, 0x295, 0x2b8, 0x2c0, 0x2c1, 0x2e0, 0x2e4,
    0x345, 0x345, 0x370, 0x373, 0x376, 0x377, 0x37a, 0x37d, 0x37f, 0x37f, 0x386, 0x386, 0x388, 0x38a, 0x38c, 0x38c, 0x38e, 0x3a1, 0x3a3, 0x3f5, 0x3f7, 0x481, 0x48a, 0x52f,
    0x531, 0x556, 0x560, 0x588, 0x10a0, 0x10c5, 0x10c7, 0x10c7, 0x10cd, 0x10cd, 0x10d0, 0x10fa, 0x10fc, 0x10ff, 0x13a0, 0x13f5, 0x13f8, 0x13fd, 0x1c80, 0x1c8a, 0x1c90, 0x1cba,
    0x1cbd, 0x1cbf, 0x1d00, 0x1dbf, 0x1e00, 0x1f15, 0x1f18, 0x1f1d, 0x1f20, 0x1f45, 0x1f48, 0x1f4d, 0x1f50, 0x1f57, 0x1f59, 0x1f59, 0x1f5b, 0x1f5b, 0x1f5d, 0x1f5d, 0x1f5f,
    0x1f7d, 0x1f80, 0x1fb4, 0x1fb6, 0x1fbc, 0x1fbe, 0x1fbe, 0x1fc2, 0x1fc4, 0x1fc6, 0x1fcc, 0x1fd0, 0x1fd3, 0x1fd6, 0x1fdb, 0x1fe0, 0x1fec, 0x1ff2, 0x1ff4, 0x1ff6, 0x1ffc,
    0x2071, 0x2071, 0x207f, 0x207f, 0x2090, 0x209c, 0x2102, 0x2102, 0x2107, 0x2107, 0x210a, 0x2113, 0x2115, 0x2115, 0x2119, 0x211d, 0x2124, 0x2124, 0x2126, 0x2126, 0x2128,
    0x2128, 0x212a, 0x212d, 0x212f, 0x2134, 0x2139, 0x2139, 0x213c, 0x213f, 0x2145, 0x2149, 0x214e, 0x214e, 0x2160, 0x217f, 0x2183, 0x2184, 0x24b6, 0x24e9, 0x2c00, 0x2ce4,
    0x2ceb, 0x2cee, 0x2cf2, 0x2cf3, 0x2d00, 0x2d25, 0x2d27, 0x2d27, 0x2d2d, 0x2d2d, 0xa640, 0xa66d, 0xa680, 0xa69d, 0xa722, 0xa787, 0xa78b, 0xa78e, 0xa790, 0xa7cd, 0xa7d0,
    0xa7d1, 0xa7d3, 0xa7d3, 0xa7d5, 0xa7dc, 0xa7f2, 0xa7f6, 0xa7f8, 0xa7fa, 0xab30, 0xab5a, 0xab5c, 0xab69, 0xab70, 0xabbf, 0xfb00, 0xfb06, 0xfb13, 0xfb17, 0xff21, 0xff3a,
    0xff41, 0xff5a, 0x10400, 0x1044f, 0x104b0, 0x104d3, 0x104d8, 0x104fb, 0x10570, 0x1057a, 0x1057c, 0x1058a, 0x1058c, 0x10592, 0x10594, 0x10595, 0x10597, 0x105a1, 0x105a3,
    0x105b1, 0x105b3, 0x105b9, 0x105bb, 0x105bc, 0x10780, 0x10780, 0x10783, 0x10785, 0x10787, 0x107b0, 0x107b2, 0x107ba, 0x10c80, 0x10cb2, 0x10cc0, 0x10cf2, 0x10d50, 0x10d65,
    0x10d70, 0x10d85, 0x118a0, 0x118df, 0x16e40, 0x16e7f, 0x1d400, 0x1d454, 0x1d456, 0x1d49c, 0x1d49e, 0x1d49f, 0x1d4a2, 0x1d4a2, 0x1d4a5, 0x1d4a6, 0x1d4a9, 0x1d4ac, 0x1d4ae,
    0x1d4b9, 0x1d4bb, 0x1d4bb, 0x1d4bd, 0x1d4c3, 0x1d4c5, 0x1d505, 0x1d507, 0x1d50a, 0x1d50d, 0x1d514, 0x1d516, 0x1d51c, 0x1d51e, 0x1d539, 0x1d53b, 0x1d53e, 0x1d540, 0x1d544,
    0x1d546, 0x1d546, 0x1d54a, 0x1d550, 0x1d552, 0x1d6a5, 0x1d6a8, 0x1d6c0, 0x1d6c2, 0x1d6da, 0x1d6dc, 0x1d6fa, 0x1d6fc, 0x1d714, 0x1d716, 0x1d734, 0x1d736, 0x1d74e, 0x1d750,
    0x1d76e, 0x1d770, 0x1d788, 0x1d78a, 0x1d7a8, 0x1d7aa, 0x1d7c2, 0x1d7c4, 0x1d7cb, 0x1df00, 0x1df09, 0x1df0b, 0x1df1e, 0x1df25, 0x1df2a, 0x1e030, 0x1e06d, 0x1e900, 0x1e943,
    0x1f130, 0x1f149, 0x1f150, 0x1f169, 0x1f170, 0x1f189
};
static const int IGNORED[] = { /* what a final sigma looks past */
    0x27, 0x27, 0x2e, 0x2e, 0x3a, 0x3a, 0x5e, 0x5e, 0x60, 0x60, 0xa8, 0xa8, 0xad, 0xad, 0xaf, 0xaf, 0xb4, 0xb4, 0xb7, 0xb8, 0x2b0, 0x36f, 0x374, 0x375, 0x37a, 0x37a, 0x384,
    0x385, 0x387, 0x387, 0x483, 0x489, 0x559, 0x559, 0x55f, 0x55f, 0x591, 0x5bd, 0x5bf, 0x5bf, 0x5c1, 0x5c2, 0x5c4, 0x5c5, 0x5c7, 0x5c7, 0x5f4, 0x5f4, 0x600, 0x605, 0x610,
    0x61a, 0x61c, 0x61c, 0x640, 0x640, 0x64b, 0x65f, 0x670, 0x670, 0x6d6, 0x6dd, 0x6df, 0x6e8, 0x6ea, 0x6ed, 0x70f, 0x70f, 0x711, 0x711, 0x730, 0x74a, 0x7a6, 0x7b0, 0x7eb,
    0x7f5, 0x7fa, 0x7fa, 0x7fd, 0x7fd, 0x816, 0x82d, 0x859, 0x85b, 0x888, 0x888, 0x890, 0x891, 0x897, 0x89f, 0x8c9, 0x902, 0x93a, 0x93a, 0x93c, 0x93c, 0x941, 0x948, 0x94d,
    0x94d, 0x951, 0x957, 0x962, 0x963, 0x971, 0x971, 0x981, 0x981, 0x9bc, 0x9bc, 0x9c1, 0x9c4, 0x9cd, 0x9cd, 0x9e2, 0x9e3, 0x9fe, 0x9fe, 0xa01, 0xa02, 0xa3c, 0xa3c, 0xa41,
    0xa42, 0xa47, 0xa48, 0xa4b, 0xa4d, 0xa51, 0xa51, 0xa70, 0xa71, 0xa75, 0xa75, 0xa81, 0xa82, 0xabc, 0xabc, 0xac1, 0xac5, 0xac7, 0xac8, 0xacd, 0xacd, 0xae2, 0xae3, 0xafa,
    0xaff, 0xb01, 0xb01, 0xb3c, 0xb3c, 0xb3f, 0xb3f, 0xb41, 0xb44, 0xb4d, 0xb4d, 0xb55, 0xb56, 0xb62, 0xb63, 0xb82, 0xb82, 0xbc0, 0xbc0, 0xbcd, 0xbcd, 0xc00, 0xc00, 0xc04,
    0xc04, 0xc3c, 0xc3c, 0xc3e, 0xc40, 0xc46, 0xc48, 0xc4a, 0xc4d, 0xc55, 0xc56, 0xc62, 0xc63, 0xc81, 0xc81, 0xcbc, 0xcbc, 0xcbf, 0xcbf, 0xcc6, 0xcc6, 0xccc, 0xccd, 0xce2,
    0xce3, 0xd00, 0xd01, 0xd3b, 0xd3c, 0xd41, 0xd44, 0xd4d, 0xd4d, 0xd62, 0xd63, 0xd81, 0xd81, 0xdca, 0xdca, 0xdd2, 0xdd4, 0xdd6, 0xdd6, 0xe31, 0xe31, 0xe34, 0xe3a, 0xe46,
    0xe4e, 0xeb1, 0xeb1, 0xeb4, 0xebc, 0xec6, 0xec6, 0xec8, 0xece, 0xf18, 0xf19, 0xf35, 0xf35, 0xf37, 0xf37, 0xf39, 0xf39, 0xf71, 0xf7e, 0xf80, 0xf84, 0xf86, 0xf87, 0xf8d,
    0xf97, 0xf99, 0xfbc, 0xfc6, 0xfc6, 0x102d, 0x1030, 0x1032, 0x1037, 0x1039, 0x103a, 0x103d, 0x103e, 0x1058, 0x1059, 0x105e, 0x1060, 0x1071, 0x1074, 0x1082, 0x1082, 0x1085,
    0x1086, 0x108d, 0x108d, 0x109d, 0x109d, 0x10fc, 0x10fc, 0x135d, 0x135f, 0x1712, 0x1714, 0x1732, 0x1733, 0x1752, 0x1753, 0x1772, 0x1773, 0x17b4, 0x17b5, 0x17b7, 0x17bd,
    0x17c6, 0x17c6, 0x17c9, 0x17d3, 0x17d7, 0x17d7, 0x17dd, 0x17dd, 0x180b, 0x180f, 0x1843, 0x1843, 0x1885, 0x1886, 0x18a9, 0x18a9, 0x1920, 0x1922, 0x1927, 0x1928, 0x1932,
    0x1932, 0x1939, 0x193b, 0x1a17, 0x1a18, 0x1a1b, 0x1a1b, 0x1a56, 0x1a56, 0x1a58, 0x1a5e, 0x1a60, 0x1a60, 0x1a62, 0x1a62, 0x1a65, 0x1a6c, 0x1a73, 0x1a7c, 0x1a7f, 0x1a7f,
    0x1aa7, 0x1aa7, 0x1ab0, 0x1ace, 0x1b00, 0x1b03, 0x1b34, 0x1b34, 0x1b36, 0x1b3a, 0x1b3c, 0x1b3c, 0x1b42, 0x1b42, 0x1b6b, 0x1b73, 0x1b80, 0x1b81, 0x1ba2, 0x1ba5, 0x1ba8,
    0x1ba9, 0x1bab, 0x1bad, 0x1be6, 0x1be6, 0x1be8, 0x1be9, 0x1bed, 0x1bed, 0x1bef, 0x1bf1, 0x1c2c, 0x1c33, 0x1c36, 0x1c37, 0x1c78, 0x1c7d, 0x1cd0, 0x1cd2, 0x1cd4, 0x1ce0,
    0x1ce2, 0x1ce8, 0x1ced, 0x1ced, 0x1cf4, 0x1cf4, 0x1cf8, 0x1cf9, 0x1d2c, 0x1d6a, 0x1d78, 0x1d78, 0x1d9b, 0x1dff, 0x1fbd, 0x1fbd, 0x1fbf, 0x1fc1, 0x1fcd, 0x1fcf, 0x1fdd,
    0x1fdf, 0x1fed, 0x1fef, 0x1ffd, 0x1ffe, 0x200b, 0x200f, 0x2018, 0x2019, 0x2024, 0x2024, 0x2027, 0x2027, 0x202a, 0x202e, 0x2060, 0x2064, 0x2066, 0x206f, 0x2071, 0x2071,
    0x207f, 0x207f, 0x2090, 0x209c, 0x20d0, 0x20f0, 0x2c7c, 0x2c7d, 0x2cef, 0x2cf1, 0x2d6f, 0x2d6f, 0x2d7f, 0x2d7f, 0x2de0, 0x2dff, 0x2e2f, 0x2e2f, 0x3005, 0x3005, 0x302a,
    0x302d, 0x3031, 0x3035, 0x303b, 0x303b, 0x3099, 0x309e, 0x30fc, 0x30fe, 0xa015, 0xa015, 0xa4f8, 0xa4fd, 0xa60c, 0xa60c, 0xa66f, 0xa672, 0xa674, 0xa67d, 0xa67f, 0xa67f,
    0xa69c, 0xa69f, 0xa6f0, 0xa6f1, 0xa700, 0xa721, 0xa770, 0xa770, 0xa788, 0xa78a, 0xa7f2, 0xa7f4, 0xa7f8, 0xa7f9, 0xa802, 0xa802, 0xa806, 0xa806, 0xa80b, 0xa80b, 0xa825,
    0xa826, 0xa82c, 0xa82c, 0xa8c4, 0xa8c5, 0xa8e0, 0xa8f1, 0xa8ff, 0xa8ff, 0xa926, 0xa92d, 0xa947, 0xa951, 0xa980, 0xa982, 0xa9b3, 0xa9b3, 0xa9b6, 0xa9b9, 0xa9bc, 0xa9bd,
    0xa9cf, 0xa9cf, 0xa9e5, 0xa9e6, 0xaa29, 0xaa2e, 0xaa31, 0xaa32, 0xaa35, 0xaa36, 0xaa43, 0xaa43, 0xaa4c, 0xaa4c, 0xaa70, 0xaa70, 0xaa7c, 0xaa7c, 0xaab0, 0xaab0, 0xaab2,
    0xaab4, 0xaab7, 0xaab8, 0xaabe, 0xaabf, 0xaac1, 0xaac1, 0xaadd, 0xaadd, 0xaaec, 0xaaed, 0xaaf3, 0xaaf4, 0xaaf6, 0xaaf6, 0xab5b, 0xab5f, 0xab69, 0xab6b, 0xabe5, 0xabe5,
    0xabe8, 0xabe8, 0xabed, 0xabed, 0xfb1e, 0xfb1e, 0xfbb2, 0xfbc2, 0xfe00, 0xfe0f, 0xfe13, 0xfe13, 0xfe20, 0xfe2f, 0xfe52, 0xfe52, 0xfe55, 0xfe55, 0xfeff, 0xfeff, 0xff07,
    0xff07, 0xff0e, 0xff0e, 0xff1a, 0xff1a, 0xff3e, 0xff3e, 0xff40, 0xff40, 0xff70, 0xff70, 0xff9e, 0xff9f, 0xffe3, 0xffe3, 0xfff9, 0xfffb, 0x101fd, 0x101fd, 0x102e0, 0x102e0,
    0x10376, 0x1037a, 0x10780, 0x10785, 0x10787, 0x107b0, 0x107b2, 0x107ba, 0x10a01, 0x10a03, 0x10a05, 0x10a06, 0x10a0c, 0x10a0f, 0x10a38, 0x10a3a, 0x10a3f, 0x10a3f, 0x10ae5,
    0x10ae6, 0x10d24, 0x10d27, 0x10d4e, 0x10d4e, 0x10d69, 0x10d6d, 0x10d6f, 0x10d6f, 0x10eab, 0x10eac, 0x10efc, 0x10eff, 0x10f46, 0x10f50, 0x10f82, 0x10f85, 0x11001, 0x11001,
    0x11038, 0x11046, 0x11070, 0x11070, 0x11073, 0x11074, 0x1107f, 0x11081, 0x110b3, 0x110b6, 0x110b9, 0x110ba, 0x110bd, 0x110bd, 0x110c2, 0x110c2, 0x110cd, 0x110cd, 0x11100,
    0x11102, 0x11127, 0x1112b, 0x1112d, 0x11134, 0x11173, 0x11173, 0x11180, 0x11181, 0x111b6, 0x111be, 0x111c9, 0x111cc, 0x111cf, 0x111cf, 0x1122f, 0x11231, 0x11234, 0x11234,
    0x11236, 0x11237, 0x1123e, 0x1123e, 0x11241, 0x11241, 0x112df, 0x112df, 0x112e3, 0x112ea, 0x11300, 0x11301, 0x1133b, 0x1133c, 0x11340, 0x11340, 0x11366, 0x1136c, 0x11370,
    0x11374, 0x113bb, 0x113c0, 0x113ce, 0x113ce, 0x113d0, 0x113d0, 0x113d2, 0x113d2, 0x113e1, 0x113e2, 0x11438, 0x1143f, 0x11442, 0x11444, 0x11446, 0x11446, 0x1145e, 0x1145e,
    0x114b3, 0x114b8, 0x114ba, 0x114ba, 0x114bf, 0x114c0, 0x114c2, 0x114c3, 0x115b2, 0x115b5, 0x115bc, 0x115bd, 0x115bf, 0x115c0, 0x115dc, 0x115dd, 0x11633, 0x1163a, 0x1163d,
    0x1163d, 0x1163f, 0x11640, 0x116ab, 0x116ab, 0x116ad, 0x116ad, 0x116b0, 0x116b5, 0x116b7, 0x116b7, 0x1171d, 0x1171d, 0x1171f, 0x1171f, 0x11722, 0x11725, 0x11727, 0x1172b,
    0x1182f, 0x11837, 0x11839, 0x1183a, 0x1193b, 0x1193c, 0x1193e, 0x1193e, 0x11943, 0x11943, 0x119d4, 0x119d7, 0x119da, 0x119db, 0x119e0, 0x119e0, 0x11a01, 0x11a0a, 0x11a33,
    0x11a38, 0x11a3b, 0x11a3e, 0x11a47, 0x11a47, 0x11a51, 0x11a56, 0x11a59, 0x11a5b, 0x11a8a, 0x11a96, 0x11a98, 0x11a99, 0x11c30, 0x11c36, 0x11c38, 0x11c3d, 0x11c3f, 0x11c3f,
    0x11c92, 0x11ca7, 0x11caa, 0x11cb0, 0x11cb2, 0x11cb3, 0x11cb5, 0x11cb6, 0x11d31, 0x11d36, 0x11d3a, 0x11d3a, 0x11d3c, 0x11d3d, 0x11d3f, 0x11d45, 0x11d47, 0x11d47, 0x11d90,
    0x11d91, 0x11d95, 0x11d95, 0x11d97, 0x11d97, 0x11ef3, 0x11ef4, 0x11f00, 0x11f01, 0x11f36, 0x11f3a, 0x11f40, 0x11f40, 0x11f42, 0x11f42, 0x11f5a, 0x11f5a, 0x13430, 0x13440,
    0x13447, 0x13455, 0x1611e, 0x16129, 0x1612d, 0x1612f, 0x16af0, 0x16af4, 0x16b30, 0x16b36, 0x16b40, 0x16b43, 0x16d40, 0x16d42, 0x16d6b, 0x16d6c, 0x16f4f, 0x16f4f, 0x16f8f,
    0x16f9f, 0x16fe0, 0x16fe1, 0x16fe3, 0x16fe4, 0x1aff0, 0x1aff3, 0x1aff5, 0x1affb, 0x1affd, 0x1affe, 0x1bc9d, 0x1bc9e, 0x1bca0, 0x1bca3, 0x1cf00, 0x1cf2d, 0x1cf30, 0x1cf46,
    0x1d167, 0x1d169, 0x1d173, 0x1d182, 0x1d185, 0x1d18b, 0x1d1aa, 0x1d1ad, 0x1d242, 0x1d244, 0x1da00, 0x1da36, 0x1da3b, 0x1da6c, 0x1da75, 0x1da75, 0x1da84, 0x1da84, 0x1da9b,
    0x1da9f, 0x1daa1, 0x1daaf, 0x1e000, 0x1e006, 0x1e008, 0x1e018, 0x1e01b, 0x1e021, 0x1e023, 0x1e024, 0x1e026, 0x1e02a, 0x1e030, 0x1e06d, 0x1e08f, 0x1e08f, 0x1e130, 0x1e13d,
    0x1e2ae, 0x1e2ae, 0x1e2ec, 0x1e2ef, 0x1e4eb, 0x1e4ef, 0x1e5ee, 0x1e5ef, 0x1e8d0, 0x1e8d6, 0x1e944, 0x1e94b, 0x1f3fb, 0x1f3ff, 0xe0001, 0xe0001, 0xe0020, 0xe007f, 0xe0100,
    0xe01ef
};
static int run_of(const int *t, int n, int width, int c) { /* the row of a table that has c between its first and last, or -1 */
    int a = 0, b = n / width - 1;
    while (a <= b) { int m = (a + b) / 2; if (c < t[m * width]) b = m - 1; else if (c > t[m * width + 1]) a = m + 1; else return m * width; }
    return -1;
}
#define RUN_OF(t, width, c) run_of(t, (int)(sizeof t / sizeof *t), width, c)
static int fold(int c, int up) {
    const int *t = up ? UPPER : LOWER; int i;
    if (c < 128) return up ? (c >= 'a' && c <= 'z' ? c - 32 : c) : c >= 'A' && c <= 'Z' ? c + 32 : c;
    i = up ? RUN_OF(UPPER, 4, c) : RUN_OF(LOWER, 4, c);
    return i < 0 || (t[i + 2] && (c - t[i]) % t[i + 2]) ? c : c + t[i + 3];
}
static int point_at(Str *s, int i) { int c = s->d[i]; return c >= 0xd800 && c < 0xdc00 && i + 1 < s->len && s->d[i + 1] >= 0xdc00 && s->d[i + 1] < 0xe000 ? 0x10000 + ((c - 0xd800) << 10) + s->d[i + 1] - 0xdc00 : c; }
static int point_before(Str *s, int i) { return i > 1 && s->d[i - 1] >= 0xdc00 && s->d[i - 1] < 0xe000 && s->d[i - 2] >= 0xd800 && s->d[i - 2] < 0xdc00 ? point_at(s, i - 2) : s->d[i - 1]; }
/* A capital sigma that ends a word becomes another letter. */
static int small_sigma(Str *s, int i) {
    int a = i, b = i + 1, c;
    while (a > 0 && RUN_OF(IGNORED, 2, c = point_before(s, a)) >= 0) a -= c > 0xffff ? 2 : 1;
    while (b < s->len && RUN_OF(IGNORED, 2, c = point_at(s, b)) >= 0) b += c > 0xffff ? 2 : 1;
    return a > 0 && RUN_OF(CASED, 2, point_before(s, a)) >= 0 && !(b < s->len && RUN_OF(CASED, 2, point_at(s, b)) >= 0) ? 0x3c2 : 0x3c3;
}
static Val change_case(Str *s, int up) {
    int i, k = 0, j; char16_t *d; Str *r = new_str(s->len * 3, &d);
    for (i = 0; i < s->len; i++) {
        int c = point_at(s, i);
        if (c > 0xffff) { c = fold(c, up) - 0x10000; i++; d[k++] = (char16_t)(0xd800 + (c >> 10)); d[k++] = (char16_t)(0xdc00 + (c & 1023)); continue; }
        if (!up && c == 0x130) { d[k++] = 'i'; d[k++] = 0x307; continue; }
        if (up && c >= 0xdf) { for (j = 0; j < (int)(sizeof LONG_UPPER / sizeof *LONG_UPPER) && LONG_UPPER[j] < c; j += 4) ; if (j < (int)(sizeof LONG_UPPER / sizeof *LONG_UPPER) && LONG_UPPER[j] == c) { for (c = 1; c < 4 && LONG_UPPER[j + c]; c++) d[k++] = (char16_t)LONG_UPPER[j + c]; continue; } }
        d[k++] = (char16_t)(!up && c == 0x3a3 ? small_sigma(s, i) : fold(c, up));
    }
    r->len = k; return js_str(r);
}
Val js_n_lower(Val s) { return change_case(s.u.s, 0); }
Val js_n_upper(Val s) { return change_case(s.u.s, 1); }
Val js_n_norm(Val s, Val f) { int i, top = same_str(f.u.s, ascii("NFC")) ? 0x300 : 0x80; for (i = 0; i < s.u.s->len; i++) if (s.u.s->d[i] >= top) return trap("Unicode normalization"); return s; }
Val js_n_join(Val v, Val sep) { Obj *a = v.u.o; Str *p = sep.u.s, *s; char16_t *d; int i, n = 0, k = 0; for (i = 0; i < a->n; i++) n += a->a[i].u.s->len + (i ? p->len : 0); s = new_str(n, &d); for (i = 0; i < a->n; i++) { if (i && p->len) { memcpy(d + k, p->d, sizeof(char16_t) * (size_t)p->len); k += p->len; } if (a->a[i].u.s->len) memcpy(d + k, a->a[i].u.s->d, sizeof(char16_t) * (size_t)a->a[i].u.s->len); k += a->a[i].u.s->len; } return js_str(s); }
Val js_n_exact(Val x) { char b[400]; snprintf(b, sizeof b, "%.60f", x.u.n); return S(b); }
Val js_n_math(Val id, Val v) {
    double x = v.u.n; int k = (int)id.u.n;
    if (!SYSTEM_MATH && k > 2 && k < 22) return js_num(v8_math(k, x));
    switch (k) { case 0: x = floor(x); break; case 1: x = ceil(x); break; case 2: x = sqrt(x); break; case 3: x = cbrt(x); break; case 4: x = sin(x); break; case 5: x = cos(x); break; case 6: x = tan(x); break; case 7: x = asin(x); break; case 8: x = acos(x); break; case 9: x = atan(x); break; case 10: x = sinh(x); break; case 11: x = cosh(x); break; case 12: x = tanh(x); break; case 13: x = asinh(x); break; case 14: x = acosh(x); break; case 15: x = atanh(x); break; case 16: x = exp(x); break; case 17: x = expm1(x); break; case 18: x = log(x); break; case 19: x = log2(x); break; case 20: x = log10(x); break; case 21: x = log1p(x); break; default: x = (float)x; }
    return js_num(x);
}
Val js_n_atan2(Val a, Val b) { return js_num(SYSTEM_MATH ? atan2(a.u.n, b.u.n) : m_atan2(a.u.n, b.u.n)); }
Val js_n_random(void) { static uint64_t s; uint64_t z; if (!s) s = (uint64_t)time(NULL) * 2862933555777941757ull ^ (uint64_t)(uintptr_t)&s; s += 0x9e3779b97f4a7c15ull; z = s; z = (z ^ z >> 30) * 0xbf58476d1ce4e5b9ull; z = (z ^ z >> 27) * 0x94d049bb133111ebull; z ^= z >> 31; return js_num((double)(z >> 11) / 9007199254740992.0); }
Val js_n_sym(Val text) { Val v; v.t = T_SYM; v.u.y = (Sym *)take(sizeof(Sym)); v.u.y->text = text; return v; }
Val js_n_symDesc(Val s) { return s.u.y->text; }
Val js_n_bigFrom(Val v) {
    if (v.t == T_BIG) return v; if (v.t == T_BOOL) return big_val(big_int(v.u.b));
    if (v.t == T_NUM) { char b[400]; if (v.u.n != floor(v.u.n) || isinf(v.u.n)) return error3("RangeError", join3("The number ", num_text(v.u.n), " cannot be converted to a BigInt because it is not an integer")); sprintf(b, "%.0f", v.u.n); return big_val(big_text(ascii(b), 0, 10)); }
    if (v.t == T_STR) { Str *s = v.u.s; int a = 0, b = s->len, r = 10; Big *g; while (a < b && is_space(s->d[a])) a++; while (b > a && is_space(s->d[b - 1])) b--; if (a == b) return big_val(big_int(0)); if (b - a > 2 && s->d[a] == '0') { int c = s->d[a + 1] | 32; r = c == 'x' ? 16 : c == 'o' ? 8 : c == 'b' ? 2 : 10; if (r != 10) a += 2; } g = big_text(cut(s, 0, b), a, r); return g ? big_val(g) : error3("SyntaxError", join3("Cannot convert ", s, " to a BigInt")); }
    return error3("TypeError", join3("Cannot convert ", describe(v), " to a BigInt"));
}

/* Insertion-ordered table behind Map and Set; removed places stay so that running iterators keep their position. */
static uint32_t hash_val(Val k) { if (k.t == T_STR) return hash_str(k.u.s); if (k.t == T_NUM) { union { double d; uint64_t u; } c; c.d = k.u.n != k.u.n ? 1.5 : k.u.n + 0.0; return (uint32_t)((c.u ^ c.u >> 32) * 2654435761u); } if (k.t == T_BOOL) return (uint32_t)k.u.b + 7; if (k.t == T_BIG) return k.u.g->n ? (uint32_t)k.u.g->d[0] * 31u : 3; if (k.t == T_UNDEF || k.t == T_NULL) return (uint32_t)k.t; return (uint32_t)((uintptr_t)k.u.p >> 4) * 2654435761u; }
static int zero_same(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM && a.u.n != a.u.n && b.u.n != b.u.n ? 1 : same(a, b); }
static int table_find(Obj *m, Val k) { int i, j; if (!m->icap) return -1; for (j = (int)(hash_val(k) & (uint32_t)(m->icap - 1)); (i = m->index[j]) != 0; j = (j + 1) & (m->icap - 1)) if (i > 0 && m->ks[i - 1].t != T_HOLE && zero_same(m->ks[i - 1], k)) return i - 1; return -1; }
Val js_n_map(void) { Obj *o = new_obj(NULL); o->kind = K_TABLE; return js_obj_val(o); }
Val js_n_mapGet(Val m, Val k) { int i = table_find(m.u.o, k); return i < 0 ? JS_UNDEF : m.u.o->a[i]; }
Val js_n_mapIdx(Val m, Val k) { return js_num(table_find(m.u.o, k)); }
Val js_n_mapSet(Val mv, Val k, Val v) {
    Obj *m = mv.u.o; int i = table_find(m, k), j;
    if (i >= 0) { m->a[i] = v; return JS_UNDEF; }
    if (k.t == T_NUM) k.u.n += 0.0;
    if (m->n == m->acap) { int c = m->acap; m->a = grow(m->a, m->n, &m->acap, m->n + 1); m->ks = grow(m->ks, m->n, &c, m->n + 1); m->icap = 16; while (m->icap < m->acap * 2) m->icap *= 2; m->index = (int *)take(sizeof(int) * (size_t)m->icap); for (i = 0; i < m->n; i++) if (m->ks[i].t != T_HOLE) { j = (int)(hash_val(m->ks[i]) & (uint32_t)(m->icap - 1)); while (m->index[j]) j = (j + 1) & (m->icap - 1); m->index[j] = i + 1; } }
    j = (int)(hash_val(k) & (uint32_t)(m->icap - 1)); while (m->index[j]) j = (j + 1) & (m->icap - 1);
    m->ks[m->n] = k; m->a[m->n] = v; m->index[j] = ++m->n; m->size++; return JS_UNDEF;
}
Val js_n_mapDel(Val m, Val k) { int i = table_find(m.u.o, k); if (i < 0) return JS_FALSE; m.u.o->ks[i] = JS_HOLE; m.u.o->a[i] = JS_UNDEF; m.u.o->size--; return JS_TRUE; }
Val js_n_mapClear(Val m) { int i; for (i = 0; i < m.u.o->n; i++) { m.u.o->ks[i] = JS_HOLE; m.u.o->a[i] = JS_UNDEF; } m.u.o->size = 0; return JS_UNDEF; }
Val js_n_mapSize(Val m) { return js_num(m.u.o->size); }
Val js_n_mapEnd(Val m) { return js_num(m.u.o->n); }
Val js_n_mapLive(Val m, Val i) { return js_bool(m.u.o->ks[(int)i.u.n].t != T_HOLE); }
Val js_n_mapKey(Val m, Val i) { return m.u.o->ks[(int)i.u.n]; }
Val js_n_mapVal(Val m, Val i) { return m.u.o->a[(int)i.u.n]; }

/* ---- the outside ---- */
static int arg_count; static char **arg_list;
static void flush(void) { fflush(stdout); }
Val js_n_write(Val fd, Val s) { int n; char *t = to_utf8(s.u.s, &n); if (fd.u.n == 1) fwrite(t, 1, (size_t)n, stdout); else { fflush(stdout); fwrite(t, 1, (size_t)n, stderr); fflush(stderr); } free(t); return JS_UNDEF; }
Val js_n_exit(Val c) { fflush(stdout); fflush(stderr); _Exit((int)c.u.n); return JS_UNDEF; }
static FILE *open_file(Str *p, const char *mode) {
    FILE *f;
#ifdef _WIN32
    wchar_t *w = (wchar_t *)calloc((size_t)p->len + 1, sizeof(wchar_t)), m[4] = {0}; int i; for (i = 0; i < p->len; i++) w[i] = p->d[i]; for (i = 0; mode[i]; i++) m[i] = mode[i]; f = _wfopen(w, m); free(w);
#else
    char *t = to_utf8(p, NULL); f = fopen(t, mode); free(t);
#endif
    return f;
}
Val js_n_read(Val p) { FILE *f = p.u.s->len ? open_file(p.u.s, "rb") : stdin; Obj *a; int c; if (!f) return JS_UNDEF; a = new_arr(256); while ((c = getc(f)) != EOF) add(a, js_num(c)); if (f != stdin) fclose(f); return js_obj_val(a); }
Val js_n_save(Val p, Val v) { FILE *f = open_file(p.u.s, "wb"); int i; if (!f) return JS_FALSE; for (i = 0; i < v.u.o->n; i++) putc(int32(to_num(v.u.o->a[i])) & 255, f); return js_bool(!fclose(f)); }
Val js_n_exists(Val p) {
#ifdef _WIN32
    char *t; int r; FILE *f = open_file(p.u.s, "rb"); if (f) { fclose(f); return JS_TRUE; } t = to_utf8(p.u.s, NULL); r = GetFileAttributesA(t) != INVALID_FILE_ATTRIBUTES; free(t); return js_bool(r);
#else
    struct stat st; char *t = to_utf8(p.u.s, NULL); int r = stat(t, &st) == 0; free(t); return js_bool(r);
#endif
}
#ifndef _WIN32
extern char **environ;
#endif
Val js_n_env(void) {
    Obj *o = new_obj(object_proto); char **e;
#ifdef _WIN32
    e = _environ;
#else
    e = environ;
#endif
    for (; e && *e; e++) { char *q = strchr(*e + 1, '='); if (q) put(o, js_str(from_utf8(*e, (int)(q - *e))), js_str(from_utf8(q + 1, (int)strlen(q + 1))), 7); }
    return js_obj_val(o);
}
Val js_n_args(void) { Obj *a = new_arr(8); int i; add(a, S("native")); add(a, S("main")); for (i = 1; i < arg_count; i++) add(a, js_str(from_utf8(arg_list[i], (int)strlen(arg_list[i])))); return js_obj_val(a); }
Val js_n_platform(void) {
#ifdef _WIN32
    return S("win32");
#elif defined(__APPLE__)
    return S("darwin");
#else
    return S("linux");
#endif
}
Val js_n_cwd(void) { char b[4096]; return getcwd(b, sizeof b) ? js_str(from_utf8(b, (int)strlen(b))) : S("."); }
#ifdef _WIN32
Val js_n_now(void) { FILETIME t; ULARGE_INTEGER u; GetSystemTimeAsFileTime(&t); u.LowPart = t.dwLowDateTime; u.HighPart = t.dwHighDateTime; return js_num(floor((double)(u.QuadPart / 10000) - 11644473600000.0)); }
Val js_n_perf(void) { static LARGE_INTEGER a, f; LARGE_INTEGER b; if (!f.QuadPart) { QueryPerformanceFrequency(&f); QueryPerformanceCounter(&a); } QueryPerformanceCounter(&b); return js_num((double)(b.QuadPart - a.QuadPart) * 1000.0 / (double)f.QuadPart); }
Val js_n_sleep(Val ms) { fflush(stdout); Sleep((DWORD)ceil(ms.u.n)); return JS_UNDEF; }
#else
Val js_n_now(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return js_num(floor((double)t.tv_sec * 1000 + (double)t.tv_nsec / 1e6)); }
Val js_n_perf(void) { static double a; struct timespec t; double b; clock_gettime(CLOCK_MONOTONIC, &t); b = (double)t.tv_sec * 1000 + (double)t.tv_nsec / 1e6; if (a == 0) a = b; return js_num(b - a); }
Val js_n_sleep(Val ms) { struct timespec t; fflush(stdout); t.tv_sec = (time_t)(ms.u.n / 1000); t.tv_nsec = (long)(fmod(ms.u.n, 1000) * 1e6); nanosleep(&t, NULL); return JS_UNDEF; }
#endif
static time_t moment(Val t) { double s = floor(t.u.n / 1000); return (time_t)(s < 0 ? 0 : s > 32503680000.0 ? 32503680000.0 : s); }
Val js_n_tz(Val t) { time_t s = moment(t); struct tm g = *gmtime(&s), l = *localtime(&s); int d = l.tm_yday - g.tm_yday; if (l.tm_year != g.tm_year) d = l.tm_year > g.tm_year ? 1 : -1; return js_num(d * 1440 + (l.tm_hour - g.tm_hour) * 60 + l.tm_min - g.tm_min); }
Val js_n_tzName(Val t) { time_t s = moment(t); char b[128]; strftime(b, sizeof b, "%Z", localtime(&s)); return js_str(from_utf8(b, (int)strlen(b))); }

/* ---- modules and start ---- */
static Val nothing(Fn *f, Val self, int n, Val *a);
void js_init(void) {
    if (object_proto) return;
    s_object = ascii("Object"); s_length = ascii("length"); s_prototype = ascii("prototype"); s_constructor = ascii("constructor"); s_name = ascii("name");
    object_proto = new_obj(NULL); names = new_obj(NULL);
    put(names, S("#Array"), S("Array"), 7); put(names, S("#Function"), S("Function"), 7);
    function_proto = object_proto; function_proto = js_fn(nothing, S(""), 0, 0, NULL).u.o; function_proto->proto = object_proto; function_proto->ready = 1;
    array_proto = object_proto; array_proto = new_arr(0); global_object = new_obj(object_proto);
}
static Val nothing(Fn *f, Val self, int n, Val *a) { (void)f; (void)self; (void)n; (void)a; return JS_UNDEF; }
Val js_require(Val id) { return js_call(intrinsic("require"), JS_UNDEF, 1, &id); }
void js_boot(int argc, char **argv) {
    arg_count = argc; arg_list = argv;
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY); _setmode(_fileno(stderr), _O_BINARY); _setmode(_fileno(stdin), _O_BINARY);
#endif
}
void js_start(Val prelude) {
    js_n_perf(); js_call(prelude, JS_UNDEF, 0, NULL);
    if (js_failed) { fputs("the library did not start\n", stderr); exit(1); }
}
void js_define(const char *id, Val load) { Val a[2]; a[0] = js_str(from_utf8(id, (int)strlen(id))); a[1] = load; js_call(intrinsic("defineModule"), JS_UNDEF, 2, a); }
static int run_here(const char *id) { Val a = js_str(from_utf8(id, (int)strlen(id))); js_call(intrinsic("main"), JS_UNDEF, 1, &a); fflush(stdout); return js_failed; }
typedef struct Start { void (*modules)(void); const char *id; int code; } Start;
static void begin(Start *s) { s->modules(); s->code = run_here(s->id); }
/* The program runs on a stack that has room for as many nested calls as Node.js allows. */
#ifdef _WIN32
static DWORD WINAPI enter(LPVOID p) { begin((Start *)p); return 0; }
int js_main(void (*modules)(void), const char *id) { Start s; HANDLE t; s.modules = modules; s.id = id; s.code = 1; t = CreateThread(NULL, 1u << 30, enter, &s, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL); if (!t) begin(&s); else WaitForSingleObject(t, INFINITE); return s.code; }
#else
static void *enter(void *p) { begin((Start *)p); return NULL; }
int js_main(void (*modules)(void), const char *id) { Start s; pthread_t t; pthread_attr_t a; s.modules = modules; s.id = id; s.code = 1; pthread_attr_init(&a); pthread_attr_setstacksize(&a, (size_t)1 << 30); if (pthread_create(&t, &a, enter, &s)) begin(&s); else pthread_join(t, NULL); return s.code; }
#endif
