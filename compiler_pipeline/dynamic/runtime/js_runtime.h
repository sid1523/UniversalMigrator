/* JavaScript values and operators for generated programs. It compiles as C11 and as C++17.
 * Memory comes from an arena that is given back when the program ends. After an operation that can throw, js_failed
 * says whether it did. */
#ifndef JS_RUNTIME_H
#define JS_RUNTIME_H

#include <stddef.h>
#include <stdint.h>
#ifndef __cplusplus
#include <math.h>
#if defined(__APPLE__) && !__has_include(<uchar.h>)
typedef __CHAR16_TYPE__ char16_t; /* the C library of macOS came without <uchar.h> */
#else
#include <uchar.h>
#endif
#elif defined(__GNUC__)
#ifndef NAN /* all that is needed of <math.h>, which is most of the time a small file takes in C++ */
#define NAN __builtin_nanf("")
#define INFINITY __builtin_inff()
#endif
#else
#include <math.h>
#endif

typedef struct Room Room;
typedef struct Str { int len; uint32_t hash; const char16_t *d; const char16_t *start; Room *room; } Str;
typedef struct Obj Obj;
typedef struct Obj Fn;
typedef struct Sym Sym;
typedef struct Big Big;
enum { T_UNDEF, T_NULL, T_BOOL, T_NUM, T_STR, T_OBJ, T_SYM, T_BIG, T_HOLE, T_PROP };
typedef struct Val { int t; union { double n; int b; Str *s; Obj *o; Sym *y; Big *g; void *p; } u; } Val;
struct Sym { Val text; };
typedef Val (*Code)(Fn *fn, Val self, int n, Val *a);
typedef struct Prop { Val k, v, set; uint8_t flags; } Prop; /* 1 writable, 2 enumerable, 4 configurable, 8 accessor */
enum { K_OBJ, K_ARR, K_FN, K_PROXY, K_MISSING, K_TABLE };
struct Obj {
    uint8_t kind, fixed, ready, length_fixed, callable, elt;
    Obj *proto; Prop *props; int np, cap, live; int *index; int icap;
    Str *cls; Val slot;
    Val *a; int n, acap;              /* array elements, or the values of a table */
    Val *ks; int size;                /* the keys of a table */
    Code code; Val **env; Str *name;
};

extern int js_failed;
static inline Val js_mk(int t) { Val v; v.t = t; v.u.n = 0; return v; }
static inline Val js_num(double n) { Val v; v.t = T_NUM; v.u.n = n; return v; }
static inline Val js_bool(int b) { Val v; v.t = T_BOOL; v.u.n = 0; v.u.b = b != 0; return v; }
static inline Val js_str(Str *s) { Val v; v.t = T_STR; v.u.s = s; return v; }
static inline Val js_obj_val(Obj *o) { Val v; v.t = T_OBJ; v.u.o = o; return v; }
#define JS_UNDEF js_mk(T_UNDEF)
#define JS_NULL js_mk(T_NULL)
#define JS_HOLE js_mk(T_HOLE)
#define JS_TRUE js_bool(1)
#define JS_FALSE js_bool(0)

Val js_ascii(const char *s);
Val *js_cell(Val v);
static inline Val js_arg(int n, Val *a, int i) { return i < n ? a[i] : JS_UNDEF; }
void js_throw(Val v);
Val js_take(void);
Val js_sloppy(Val v);
int js_truthy(Val v);
Val js_fn(Code code, Val name, int length, int n, Val **cells);
Val js_obj(void);
Val js_arr(int n, Val *a);
Val js_arguments(int n, Val *a);
Val js_call(Val f, Val self, int n, Val *a);
Val js_callm(Val o, Val k, int n, Val *a);
Val js_new(Val f, int n, Val *a);
Val js_push(Val a, Val v);
Val js_put(Val o, Val k, Val v);
Val js_defGet(Val o, Val k, Val f);
Val js_defSet(Val o, Val k, Val f);
Val js_setProtoLit(Val o, Val p);
Val js_get(Val o, Val k);
Val js_set(Val o, Val k, Val v);
Val js_del(Val o, Val k);
Val js_global(Val name);
Val js_globalOr(Val name);
Val js_setGlobal(Val name, Val v);
Val js_forIn(Val o);
Val js_forNext(Val keys, Val at);
Val js_propkey(Val k);
Val js_str_(Val v);
Val js_typeof(Val v);
Val js_not(Val v);
Val js_nullish(Val v);
Val js_isUndef(Val v);
Val js_missing(Val name);
Val js_trap(Val what);
Val js_bigint(Val s);
Val js_regex(Val source, Val flags);
Val js_require(Val id);
Val js_num_(Val v);
Val js_neg(Val v); Val js_bitnot(Val v); Val js_inc(Val v); Val js_dec(Val v);
Val js_add(Val a, Val b); Val js_sub(Val a, Val b); Val js_mul(Val a, Val b); Val js_div(Val a, Val b); Val js_mod(Val a, Val b); Val js_pow(Val a, Val b);
Val js_band(Val a, Val b); Val js_bor(Val a, Val b); Val js_bxor(Val a, Val b); Val js_shl(Val a, Val b); Val js_shr(Val a, Val b); Val js_ushr(Val a, Val b);
Val js_seq(Val a, Val b); Val js_sne(Val a, Val b); Val js_eq(Val a, Val b); Val js_ne(Val a, Val b);
Val js_lt(Val a, Val b); Val js_le(Val a, Val b); Val js_gt(Val a, Val b); Val js_ge(Val a, Val b);
Val js_instanceOf(Val v, Val c); Val js_hasProp(Val k, Val o);

/* What the library in Prelude is built on. */
Val js_n_global(void); Val js_n_objectProto(void); Val js_n_functionProto(void); Val js_n_arrayProto(void);
Val js_n_missing(Val name); Val js_n_trap(Val what); Val js_n_intrinsic(Val name, Val v); Val js_n_propKey(Val k);
Val js_n_box(Val v); Val js_n_prim(Val v, Val hint); Val js_n_objNew(Val p); Val js_n_proto(Val o); Val js_n_setProto(Val o, Val p);
Val js_n_keys(Val o, Val mode); Val js_n_getOwn(Val o, Val k); Val js_n_define(Val o, Val k, Val v, Val flags); Val js_n_defineAcc(Val o, Val k, Val get, Val set, Val flags);
Val js_n_ext(Val o); Val js_n_noExt(Val o); Val js_n_cls(Val o); Val js_n_setCls(Val o, Val s); Val js_n_slot(Val o); Val js_n_setSlot(Val o, Val v);
Val js_n_isObj(Val v); Val js_n_isArr(Val v); Val js_n_elt(Val v); Val js_n_typed(Val kind, Val n); Val js_n_isProxy(Val v); Val js_n_proxy(Val slot, Val callable);
Val js_n_getWith(Val o, Val k, Val self); Val js_n_setWith(Val o, Val k, Val v, Val self); Val js_n_del(Val o, Val k);
Val js_n_apply(Val f, Val self, Val args); Val js_n_construct(Val f, Val args, Val target);
Val js_n_slice(Val v, Val a, Val b); Val js_n_splice(Val v, Val at, Val del, Val items);
Val js_n_sub(Val s, Val a, Val b); Val js_n_code(Val s, Val i); Val js_n_index(Val s, Val t, Val i); Val js_n_fromCodes(Val a); Val js_n_lower(Val s); Val js_n_upper(Val s); Val js_n_norm(Val s, Val f); Val js_n_join(Val a, Val sep);
Val js_n_exact(Val x); Val js_n_math(Val id, Val x); Val js_n_atan2(Val a, Val b); Val js_n_pow(Val a, Val b); Val js_n_random(void);
Val js_n_sym(Val text); Val js_n_symDesc(Val s); Val js_n_bigNum(Val v); Val js_n_bigStr(Val v, Val r); Val js_n_bigFrom(Val v);
Val js_n_map(void); Val js_n_mapGet(Val m, Val k); Val js_n_mapIdx(Val m, Val k); Val js_n_mapSet(Val m, Val k, Val v); Val js_n_mapDel(Val m, Val k); Val js_n_mapClear(Val m); Val js_n_mapSize(Val m); Val js_n_mapEnd(Val m); Val js_n_mapLive(Val m, Val i); Val js_n_mapKey(Val m, Val i); Val js_n_mapVal(Val m, Val i);
Val js_n_write(Val fd, Val s); Val js_n_exit(Val c); Val js_n_read(Val p); Val js_n_save(Val p, Val a); Val js_n_exists(Val p); Val js_n_env(void); Val js_n_args(void); Val js_n_platform(void); Val js_n_cwd(void); Val js_n_now(void); Val js_n_perf(void); Val js_n_sleep(Val ms); Val js_n_tz(Val t); Val js_n_tzName(Val t);

/* Modules and start. */
void js_init(void);
void js_boot(int argc, char **argv);
void js_start(Val prelude);
void js_define(const char *id, Val load);
void js_modules(void);
int js_main(void (*modules)(void), const char *id);

/* The same operators for two numbers without a call; anything else goes to the functions above. */
#ifndef JS_RUNTIME_ITSELF
static inline int js_is32(Val v) { return v.t == T_NUM && v.u.n >= -2147483648.0 && v.u.n <= 2147483647.0 && v.u.n == (double)(int32_t)v.u.n; }
static inline Val js_add_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n + b.u.n) : js_add(a, b); }
static inline Val js_sub_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n - b.u.n) : js_sub(a, b); }
static inline Val js_mul_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n * b.u.n) : js_mul(a, b); }
static inline Val js_div_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_num(a.u.n / b.u.n) : js_div(a, b); }
static inline Val js_lt_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n < b.u.n) : js_lt(a, b); }
static inline Val js_le_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n <= b.u.n) : js_le(a, b); }
static inline Val js_gt_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n > b.u.n) : js_gt(a, b); }
static inline Val js_ge_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n >= b.u.n) : js_ge(a, b); }
static inline Val js_seq_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n == b.u.n) : js_seq(a, b); }
static inline Val js_sne_fast(Val a, Val b) { return a.t == T_NUM && b.t == T_NUM ? js_bool(a.u.n != b.u.n) : js_sne(a, b); }
static inline Val js_mod_fast(Val a, Val b) { return js_is32(a) && js_is32(b) && a.u.n > 0 && b.u.n > 0 ? js_num((double)((int32_t)a.u.n % (int32_t)b.u.n)) : js_mod(a, b); }
static inline Val js_band_fast(Val a, Val b) { return js_is32(a) && js_is32(b) ? js_num((double)((int32_t)a.u.n & (int32_t)b.u.n)) : js_band(a, b); }
static inline Val js_bor_fast(Val a, Val b) { return js_is32(a) && js_is32(b) ? js_num((double)((int32_t)a.u.n | (int32_t)b.u.n)) : js_bor(a, b); }
static inline Val js_bxor_fast(Val a, Val b) { return js_is32(a) && js_is32(b) ? js_num((double)((int32_t)a.u.n ^ (int32_t)b.u.n)) : js_bxor(a, b); }
static inline int js_truthy_fast(Val v) { return v.t == T_BOOL ? v.u.b : js_truthy(v); }
static inline Val js_inc_fast(Val v) { return v.t == T_NUM ? js_num(v.u.n + 1) : js_inc(v); }
static inline Val js_dec_fast(Val v) { return v.t == T_NUM ? js_num(v.u.n - 1) : js_dec(v); }
#define js_inc js_inc_fast
#define js_dec js_dec_fast
#define js_add js_add_fast
#define js_sub js_sub_fast
#define js_mul js_mul_fast
#define js_div js_div_fast
#define js_mod js_mod_fast
#define js_lt js_lt_fast
#define js_le js_le_fast
#define js_gt js_gt_fast
#define js_ge js_ge_fast
#define js_seq js_seq_fast
#define js_sne js_sne_fast
#define js_band js_band_fast
#define js_bor js_bor_fast
#define js_bxor js_bxor_fast
#define js_truthy js_truthy_fast
#endif

#endif
