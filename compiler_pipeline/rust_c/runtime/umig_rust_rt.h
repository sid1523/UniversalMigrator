/* Standalone header-only C11 runtime for `umig rust-c` (Rust 2021 semantics).
 *
 * Panics exit with status 101; unmapped stdlib traps exit with status 70.
 * Arithmetic helpers enforce Rust overflow-check semantics without C UB.
 */
#ifndef UMIG_RUST_RT_H
#define UMIG_RUST_RT_H

#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

static inline void umig_panic(const char *msg) {
    fprintf(stderr, "thread 'main' panicked at %s\n", msg ? msg : "explicit panic");
    fflush(stderr);
    exit(101);
}

static inline void umig_trap(const char *msg) {
    fprintf(stderr, "umig trap (unmapped Rust stdlib): %s\n", msg ? msg : "unsupported");
    fflush(stderr);
    exit(70);
}

static inline void *umig_xmalloc(size_t n) {
    void *p = malloc(n ? n : 1);
    if (!p) umig_panic("out of memory");
    return p;
}

static inline void *umig_xrealloc(void *ptr, size_t n) {
    void *p = realloc(ptr, n ? n : 1);
    if (!p) umig_panic("out of memory");
    return p;
}

/* ---- Checked / wrapping / saturating arithmetic ---- */
/* C widens 8- and 16-bit operands to int: ~ then sets high bits, and a product can overflow. Hence (U)~ and 1U *. */
#define UMIG_DEF_SIGNED_ARITH(Name, T, U, TMIN, TMAX, BITS) \
    static inline T umig_add_##Name(T a, T b) { \
        if ((b > 0 && a > (T)(TMAX - b)) || (b < 0 && a < (T)(TMIN - b))) \
            umig_panic("attempt to add with overflow"); \
        return (T)((U)a + (U)b); \
    } \
    static inline T umig_sub_##Name(T a, T b) { \
        if ((b < 0 && a > (T)(TMAX + b)) || (b > 0 && a < (T)(TMIN + b))) \
            umig_panic("attempt to subtract with overflow"); \
        return (T)((U)a - (U)b); \
    } \
    static inline T umig_mul_##Name(T a, T b) { \
        if (a == 0 || b == 0) return 0; \
        if ((a == -1 && b == TMIN) || (b == -1 && a == TMIN)) \
            umig_panic("attempt to multiply with overflow"); \
        T r = (T)(1U * (U)a * (U)b); \
        if (r / b != a) umig_panic("attempt to multiply with overflow"); \
        return r; \
    } \
    static inline T umig_div_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to divide by zero"); \
        if (a == TMIN && b == -1) umig_panic("attempt to divide with overflow"); \
        return (T)(a / b); \
    } \
    static inline T umig_rem_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to calculate the remainder with a divisor of zero"); \
        if (a == TMIN && b == -1) umig_panic("attempt to calculate the remainder with overflow"); \
        return (T)(a % b); \
    } \
    static inline T umig_neg_##Name(T a) { \
        if (a == TMIN) umig_panic("attempt to negate with overflow"); \
        return (T)(-(U)a); \
    } \
    static inline T umig_wrapping_add_##Name(T a, T b) { return (T)((U)a + (U)b); } \
    static inline T umig_wrapping_sub_##Name(T a, T b) { return (T)((U)a - (U)b); } \
    static inline T umig_wrapping_mul_##Name(T a, T b) { return (T)(1U * (U)a * (U)b); } \
    static inline T umig_wrapping_neg_##Name(T a) { return (T)(0U - (U)a); } \
    static inline T umig_saturating_add_##Name(T a, T b) { \
        if (b > 0 && a > (T)(TMAX - b)) return TMAX; \
        if (b < 0 && a < (T)(TMIN - b)) return TMIN; \
        return (T)((U)a + (U)b); \
    } \
    static inline T umig_saturating_sub_##Name(T a, T b) { \
        if (b < 0 && a > (T)(TMAX + b)) return TMAX; \
        if (b > 0 && a < (T)(TMIN + b)) return TMIN; \
        return (T)((U)a - (U)b); \
    } \
    static inline T umig_saturating_mul_##Name(T a, T b) { \
        if (a == 0 || b == 0) return 0; \
        if ((a == -1 && b == TMIN) || (b == -1 && a == TMIN)) return TMAX; \
        T r = (T)(1U * (U)a * (U)b); \
        if (r / b != a) return ((a > 0) == (b > 0)) ? TMAX : TMIN; \
        return r; \
    } \
    static inline T umig_saturating_neg_##Name(T a) { return a == TMIN ? TMAX : (T)(-a); } \
    static inline T umig_shl_##Name(T a, uint32_t s) { \
        if (s >= (uint32_t)(BITS)) umig_panic("attempt to shift left with overflow"); \
        return (T)((U)a << s); \
    } \
    static inline T umig_shr_##Name(T a, uint32_t s) { \
        if (s >= (uint32_t)(BITS)) umig_panic("attempt to shift right with overflow"); \
        if (a >= 0) return (T)((U)a >> s); \
        return (T)(U)~((U)~(U)a >> s); \
    } \
    static inline T umig_wrapping_shl_##Name(T a, uint32_t s) { return (T)((U)a << (s & ((BITS) - 1))); } \
    static inline T umig_wrapping_shr_##Name(T a, uint32_t s) { \
        uint32_t k = s & ((BITS) - 1); \
        if (a >= 0) return (T)((U)a >> k); \
        return (T)(U)~((U)~(U)a >> k); \
    } \
    static inline T umig_abs_##Name(T a) { \
        if (a == TMIN) umig_panic("attempt to negate with overflow"); \
        return a < 0 ? (T)(-a) : a; \
    } \
    static inline T umig_min_##Name(T a, T b) { return a < b ? a : b; } \
    static inline T umig_max_##Name(T a, T b) { return a > b ? a : b; } \
    static inline T umig_clamp_##Name(T x, T lo, T hi) { \
        if (lo > hi) umig_panic("min > max in clamp"); \
        return x < lo ? lo : (x > hi ? hi : x); \
    } \
    static inline uint32_t umig_leading_zeros_##Name(T x) { \
        U v = (U)x; \
        if (v == 0) return (uint32_t)(BITS); \
        uint32_t n = 0; \
        U mask = (U)1 << ((BITS) - 1); \
        while ((v & mask) == 0) { n++; v <<= 1; } \
        return n; \
    } \
    static inline uint32_t umig_trailing_zeros_##Name(T x) { \
        U v = (U)x; \
        if (v == 0) return (uint32_t)(BITS); \
        uint32_t n = 0; \
        while ((v & (U)1) == 0) { n++; v >>= 1; } \
        return n; \
    } \
    static inline uint32_t umig_count_ones_##Name(T x) { \
        U v = (U)x; uint32_t n = 0; \
        while (v) { n += (uint32_t)(v & 1); v >>= 1; } \
        return n; \
    } \
    static inline uint32_t umig_count_zeros_##Name(T x) { return (uint32_t)(BITS) - umig_count_ones_##Name(x); } \
    static inline uint32_t umig_leading_ones_##Name(T x) { return umig_leading_zeros_##Name((T)(~(U)x)); } \
    static inline uint32_t umig_trailing_ones_##Name(T x) { return umig_trailing_zeros_##Name((T)(~(U)x)); } \
    static inline T umig_rotate_left_##Name(T x, uint32_t n) { \
        U v = (U)x; uint32_t k = n & ((BITS) - 1); \
        return (T)(k == 0 ? v : ((v << k) | (v >> ((BITS) - k)))); \
    } \
    static inline T umig_rotate_right_##Name(T x, uint32_t n) { \
        U v = (U)x; uint32_t k = n & ((BITS) - 1); \
        return (T)(k == 0 ? v : ((v >> k) | (v << ((BITS) - k)))); \
    } \
    static inline T umig_pow_##Name(T base, uint32_t exp) { \
        T acc = 1; T b = base; \
        while (exp > 0) { \
            if (exp & 1) acc = umig_mul_##Name(acc, b); \
            exp >>= 1; \
            if (exp > 0) b = umig_mul_##Name(b, b); \
        } \
        return acc; \
    } \
    static inline T umig_wrapping_pow_##Name(T base, uint32_t exp) { \
        U acc = 1; U b = (U)base; \
        while (exp > 0) { \
            if (exp & 1) acc *= b; \
            exp >>= 1; \
            if (exp > 0) b *= b; \
        } \
        return (T)acc; \
    } \
    static inline T umig_reverse_bits_##Name(T x) { \
        U v = (U)x; U r = 0; \
        for (int i = 0; i < (BITS); ++i) { r = (U)((r << 1) | (v & 1)); v >>= 1; } \
        return (T)r; \
    } \
    static inline T umig_div_euclid_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to divide by zero"); \
        if (a == TMIN && b == -1) umig_panic("attempt to divide with overflow"); \
        T q = (T)(a / b); \
        T r = (T)(a % b); \
        if (r < 0) q = (T)(b > 0 ? q - 1 : q + 1); \
        return q; \
    } \
    static inline T umig_rem_euclid_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to calculate the remainder with a divisor of zero"); \
        if (a == TMIN && b == -1) umig_panic("attempt to calculate the remainder with overflow"); \
        T r = (T)(a % b); \
        if (r < 0) r = (T)(b > 0 ? r + b : r - b); \
        return r; \
    } \
    static inline U umig_abs_diff_##Name(T a, T b) { \
        return a >= b ? (U)((U)a - (U)b) : (U)((U)b - (U)a); \
    } \
    static inline T umig_signum_##Name(T a) { return (T)((a > 0) - (a < 0)); } \
    static inline T umig_wrapping_div_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to divide by zero"); \
        return (a == TMIN && b == -1) ? TMIN : (T)(a / b); \
    } \
    static inline T umig_wrapping_rem_##Name(T a, T b) { \
        if (b == 0) umig_panic("attempt to calculate the remainder with a divisor of zero"); \
        return (a == TMIN && b == -1) ? (T)0 : (T)(a % b); \
    } \
    static inline T umig_wrapping_abs_##Name(T a) { \
        return a == TMIN ? TMIN : (a < 0 ? (T)(-a) : a); \
    } \
    static inline T umig_saturating_pow_##Name(T base, uint32_t exp) { \
        T acc = 1; T b = base; \
        while (exp > 0) { \
            if (exp & 1) acc = umig_saturating_mul_##Name(acc, b); \
            exp >>= 1; \
            if (exp > 0) b = umig_saturating_mul_##Name(b, b); \
        } \
        return acc; \
    } \
    static inline uint32_t umig_ilog2_##Name(T x) { \
        if (x <= 0) umig_panic("argument of integer logarithm must be positive"); \
        return (uint32_t)(BITS) - 1u - umig_leading_zeros_##Name(x); \
    }

#define UMIG_DEF_UNSIGNED_ARITH(Name, U, UMAX, BITS) \
    static inline U umig_add_##Name(U a, U b) { \
        if (a > (U)(UMAX - b)) umig_panic("attempt to add with overflow"); \
        return (U)(a + b); \
    } \
    static inline U umig_sub_##Name(U a, U b) { \
        if (a < b) umig_panic("attempt to subtract with overflow"); \
        return (U)(a - b); \
    } \
    static inline U umig_mul_##Name(U a, U b) { \
        if (a != 0 && b > (U)(UMAX / a)) umig_panic("attempt to multiply with overflow"); \
        return (U)(1U * a * b); \
    } \
    static inline U umig_div_##Name(U a, U b) { \
        if (b == 0) umig_panic("attempt to divide by zero"); \
        return (U)(a / b); \
    } \
    static inline U umig_rem_##Name(U a, U b) { \
        if (b == 0) umig_panic("attempt to calculate the remainder with a divisor of zero"); \
        return (U)(a % b); \
    } \
    static inline U umig_wrapping_add_##Name(U a, U b) { return (U)(a + b); } \
    static inline U umig_wrapping_sub_##Name(U a, U b) { return (U)(a - b); } \
    static inline U umig_wrapping_mul_##Name(U a, U b) { return (U)(1U * a * b); } \
    static inline U umig_wrapping_neg_##Name(U a) { return (U)((U)0 - a); } \
    static inline U umig_saturating_add_##Name(U a, U b) { \
        return (a > (U)(UMAX - b)) ? UMAX : (U)(a + b); \
    } \
    static inline U umig_saturating_sub_##Name(U a, U b) { return a < b ? (U)0 : (U)(a - b); } \
    static inline U umig_saturating_mul_##Name(U a, U b) { \
        if (a != 0 && b > (U)(UMAX / a)) return UMAX; \
        return (U)(1U * a * b); \
    } \
    static inline U umig_shl_##Name(U a, uint32_t s) { \
        if (s >= (uint32_t)(BITS)) umig_panic("attempt to shift left with overflow"); \
        return (U)(a << s); \
    } \
    static inline U umig_shr_##Name(U a, uint32_t s) { \
        if (s >= (uint32_t)(BITS)) umig_panic("attempt to shift right with overflow"); \
        return (U)(a >> s); \
    } \
    static inline U umig_wrapping_shl_##Name(U a, uint32_t s) { return (U)(a << (s & ((BITS) - 1))); } \
    static inline U umig_wrapping_shr_##Name(U a, uint32_t s) { return (U)(a >> (s & ((BITS) - 1))); } \
    static inline U umig_min_##Name(U a, U b) { return a < b ? a : b; } \
    static inline U umig_max_##Name(U a, U b) { return a > b ? a : b; } \
    static inline U umig_clamp_##Name(U x, U lo, U hi) { \
        if (lo > hi) umig_panic("min > max in clamp"); \
        return x < lo ? lo : (x > hi ? hi : x); \
    } \
    static inline uint32_t umig_leading_zeros_##Name(U x) { \
        if (x == 0) return (uint32_t)(BITS); \
        uint32_t n = 0; \
        U mask = (U)1 << ((BITS) - 1); \
        while ((x & mask) == 0) { n++; x <<= 1; } \
        return n; \
    } \
    static inline uint32_t umig_trailing_zeros_##Name(U x) { \
        if (x == 0) return (uint32_t)(BITS); \
        uint32_t n = 0; \
        while ((x & (U)1) == 0) { n++; x >>= 1; } \
        return n; \
    } \
    static inline uint32_t umig_count_ones_##Name(U x) { \
        uint32_t n = 0; \
        while (x) { n += (uint32_t)(x & 1); x >>= 1; } \
        return n; \
    } \
    static inline uint32_t umig_count_zeros_##Name(U x) { return (uint32_t)(BITS) - umig_count_ones_##Name(x); } \
    static inline uint32_t umig_leading_ones_##Name(U x) { return umig_leading_zeros_##Name((U)(~x)); } \
    static inline uint32_t umig_trailing_ones_##Name(U x) { return umig_trailing_zeros_##Name((U)(~x)); } \
    static inline U umig_rotate_left_##Name(U x, uint32_t n) { \
        uint32_t k = n & ((BITS) - 1); \
        return (U)(k == 0 ? x : ((x << k) | (x >> ((BITS) - k)))); \
    } \
    static inline U umig_rotate_right_##Name(U x, uint32_t n) { \
        uint32_t k = n & ((BITS) - 1); \
        return (U)(k == 0 ? x : ((x >> k) | (x << ((BITS) - k)))); \
    } \
    static inline U umig_pow_##Name(U base, uint32_t exp) { \
        U acc = 1; U b = base; \
        while (exp > 0) { \
            if (exp & 1) acc = umig_mul_##Name(acc, b); \
            exp >>= 1; \
            if (exp > 0) b = umig_mul_##Name(b, b); \
        } \
        return acc; \
    } \
    static inline U umig_wrapping_pow_##Name(U base, uint32_t exp) { \
        U acc = 1; U b = base; \
        while (exp > 0) { \
            if (exp & 1) acc *= b; \
            exp >>= 1; \
            if (exp > 0) b *= b; \
        } \
        return acc; \
    } \
    static inline U umig_reverse_bits_##Name(U x) { \
        U r = 0; \
        for (int i = 0; i < (BITS); ++i) { r = (U)((r << 1) | (x & 1)); x >>= 1; } \
        return r; \
    } \
    static inline U umig_div_euclid_##Name(U a, U b) { return umig_div_##Name(a, b); } \
    static inline U umig_rem_euclid_##Name(U a, U b) { return umig_rem_##Name(a, b); } \
    static inline U umig_abs_diff_##Name(U a, U b) { return a >= b ? (U)(a - b) : (U)(b - a); } \
    static inline U umig_wrapping_div_##Name(U a, U b) { return umig_div_##Name(a, b); } \
    static inline U umig_wrapping_rem_##Name(U a, U b) { return umig_rem_##Name(a, b); } \
    static inline bool umig_is_power_of_two_##Name(U x) { return x != 0 && (x & (U)(x - 1)) == 0; } \
    static inline uint32_t umig_ilog2_##Name(U x) { \
        if (x == 0) umig_panic("argument of integer logarithm must be positive"); \
        return (uint32_t)(BITS) - 1u - umig_leading_zeros_##Name(x); \
    } \
    static inline U umig_next_power_of_two_##Name(U x) { \
        if (x <= 1) return (U)1; \
        uint32_t lz = umig_leading_zeros_##Name((U)(x - 1)); \
        if (lz == 0) umig_panic("attempt to add with overflow"); \
        return (U)((U)1 << ((BITS) - lz)); \
    } \
    static inline U umig_saturating_pow_##Name(U base, uint32_t exp) { \
        U acc = 1; U b = base; \
        while (exp > 0) { \
            if (exp & 1) acc = umig_saturating_mul_##Name(acc, b); \
            exp >>= 1; \
            if (exp > 0) b = umig_saturating_mul_##Name(b, b); \
        } \
        return acc; \
    }

UMIG_DEF_SIGNED_ARITH(i8, int8_t, uint8_t, INT8_MIN, INT8_MAX, 8)
UMIG_DEF_SIGNED_ARITH(i16, int16_t, uint16_t, INT16_MIN, INT16_MAX, 16)
UMIG_DEF_SIGNED_ARITH(i32, int32_t, uint32_t, INT32_MIN, INT32_MAX, 32)
UMIG_DEF_SIGNED_ARITH(i64, int64_t, uint64_t, INT64_MIN, INT64_MAX, 64)
UMIG_DEF_SIGNED_ARITH(isize, ptrdiff_t, size_t, PTRDIFF_MIN, PTRDIFF_MAX, (int)(sizeof(ptrdiff_t) * 8))

UMIG_DEF_UNSIGNED_ARITH(u8, uint8_t, UINT8_MAX, 8)
UMIG_DEF_UNSIGNED_ARITH(u16, uint16_t, UINT16_MAX, 16)
UMIG_DEF_UNSIGNED_ARITH(u32, uint32_t, UINT32_MAX, 32)
UMIG_DEF_UNSIGNED_ARITH(u64, uint64_t, UINT64_MAX, 64)
UMIG_DEF_UNSIGNED_ARITH(usize, size_t, SIZE_MAX, (int)(sizeof(size_t) * 8))

static inline uint8_t umig_swap_bytes_u8(uint8_t x) { return x; }
static inline int8_t umig_swap_bytes_i8(int8_t x) { return x; }
static inline uint16_t umig_swap_bytes_u16(uint16_t x) { return (uint16_t)((x >> 8) | (x << 8)); }
static inline int16_t umig_swap_bytes_i16(int16_t x) { return (int16_t)umig_swap_bytes_u16((uint16_t)x); }
static inline uint32_t umig_swap_bytes_u32(uint32_t x) {
    return ((x & 0x000000FFu) << 24) | ((x & 0x0000FF00u) << 8) |
           ((x & 0x00FF0000u) >> 8)  | ((x & 0xFF000000u) >> 24);
}
static inline int32_t umig_swap_bytes_i32(int32_t x) { return (int32_t)umig_swap_bytes_u32((uint32_t)x); }
static inline uint64_t umig_swap_bytes_u64(uint64_t x) {
    return ((x & 0x00000000000000FFULL) << 56) | ((x & 0x000000000000FF00ULL) << 40) |
           ((x & 0x0000000000FF0000ULL) << 24) | ((x & 0x00000000FF000000ULL) << 8)  |
           ((x & 0x000000FF00000000ULL) >> 8)  | ((x & 0x0000FF0000000000ULL) >> 24) |
           ((x & 0x00FF000000000000ULL) >> 40) | ((x & 0xFF00000000000000ULL) >> 56);
}
static inline int64_t umig_swap_bytes_i64(int64_t x) { return (int64_t)umig_swap_bytes_u64((uint64_t)x); }
static inline size_t umig_swap_bytes_usize(size_t x) {
    return sizeof(size_t) == 8 ? (size_t)umig_swap_bytes_u64((uint64_t)x) : (size_t)umig_swap_bytes_u32((uint32_t)x);
}
static inline ptrdiff_t umig_swap_bytes_isize(ptrdiff_t x) { return (ptrdiff_t)umig_swap_bytes_usize((size_t)x); }

/* ---- Portable unaligned endian helpers (from FStarLang/karamel & AeneasVerif/eurydice, Apache-2.0/MIT) ---- */
static inline bool umig_host_is_le(void) {
    uint16_t one = 1;
    uint8_t b = 0;
    memcpy(&b, &one, 1);
    return b == 1;
}
static inline uint16_t umig_load16_le(const uint8_t *p) {
    uint16_t v; memcpy(&v, p, 2); return umig_host_is_le() ? v : umig_swap_bytes_u16(v);
}
static inline uint16_t umig_load16_be(const uint8_t *p) {
    uint16_t v; memcpy(&v, p, 2); return umig_host_is_le() ? umig_swap_bytes_u16(v) : v;
}
static inline uint32_t umig_load32_le(const uint8_t *p) {
    uint32_t v; memcpy(&v, p, 4); return umig_host_is_le() ? v : umig_swap_bytes_u32(v);
}
static inline uint32_t umig_load32_be(const uint8_t *p) {
    uint32_t v; memcpy(&v, p, 4); return umig_host_is_le() ? umig_swap_bytes_u32(v) : v;
}
static inline uint64_t umig_load64_le(const uint8_t *p) {
    uint64_t v; memcpy(&v, p, 8); return umig_host_is_le() ? v : umig_swap_bytes_u64(v);
}
static inline uint64_t umig_load64_be(const uint8_t *p) {
    uint64_t v; memcpy(&v, p, 8); return umig_host_is_le() ? umig_swap_bytes_u64(v) : v;
}
static inline void umig_store16_le(uint8_t *p, uint16_t v) {
    uint16_t o = umig_host_is_le() ? v : umig_swap_bytes_u16(v); memcpy(p, &o, 2);
}
static inline void umig_store16_be(uint8_t *p, uint16_t v) {
    uint16_t o = umig_host_is_le() ? umig_swap_bytes_u16(v) : v; memcpy(p, &o, 2);
}
static inline void umig_store32_le(uint8_t *p, uint32_t v) {
    uint32_t o = umig_host_is_le() ? v : umig_swap_bytes_u32(v); memcpy(p, &o, 4);
}
static inline void umig_store32_be(uint8_t *p, uint32_t v) {
    uint32_t o = umig_host_is_le() ? umig_swap_bytes_u32(v) : v; memcpy(p, &o, 4);
}
static inline void umig_store64_le(uint8_t *p, uint64_t v) {
    uint64_t o = umig_host_is_le() ? v : umig_swap_bytes_u64(v); memcpy(p, &o, 8);
}
static inline void umig_store64_be(uint8_t *p, uint64_t v) {
    uint64_t o = umig_host_is_le() ? umig_swap_bytes_u64(v) : v; memcpy(p, &o, 8);
}
static inline uint32_t umig_f32_to_bits(float x) { uint32_t b; memcpy(&b, &x, 4); return b; }
static inline float umig_f32_from_bits(uint32_t b) { float x; memcpy(&x, &b, 4); return x; }
static inline uint64_t umig_f64_to_bits(double x) { uint64_t b; memcpy(&b, &x, 8); return b; }
static inline double umig_f64_from_bits(uint64_t b) { double x; memcpy(&x, &b, 8); return x; }

/* ---- Rust 1.45+ saturating float-to-int casts ---- */
static inline int64_t umig_f64_to_i64(double x) {
    if (isnan(x)) return 0;
    if (x >= 9223372036854775808.0) return INT64_MAX;
    if (x <= -9223372036854775808.0) return INT64_MIN;
    return (int64_t)x;
}
static inline uint64_t umig_f64_to_u64(double x) {
    if (isnan(x) || x <= 0.0) return 0;
    if (x >= 18446744073709551616.0) return UINT64_MAX;
    return (uint64_t)x;
}
static inline int32_t umig_f64_to_i32(double x) {
    if (isnan(x)) return 0;
    if (x >= (double)INT32_MAX) return INT32_MAX;
    if (x <= (double)INT32_MIN) return INT32_MIN;
    return (int32_t)x;
}
static inline uint32_t umig_f64_to_u32(double x) {
    if (isnan(x) || x <= 0.0) return 0;
    if (x >= (double)UINT32_MAX) return UINT32_MAX;
    return (uint32_t)x;
}
static inline int16_t umig_f64_to_i16(double x) {
    int32_t v = umig_f64_to_i32(x);
    return v > INT16_MAX ? INT16_MAX : (v < INT16_MIN ? INT16_MIN : (int16_t)v);
}
static inline uint16_t umig_f64_to_u16(double x) {
    uint32_t v = umig_f64_to_u32(x);
    return v > UINT16_MAX ? UINT16_MAX : (uint16_t)v;
}
static inline int8_t umig_f64_to_i8(double x) {
    int32_t v = umig_f64_to_i32(x);
    return v > INT8_MAX ? INT8_MAX : (v < INT8_MIN ? INT8_MIN : (int8_t)v);
}
static inline uint8_t umig_f64_to_u8(double x) {
    uint32_t v = umig_f64_to_u32(x);
    return v > UINT8_MAX ? UINT8_MAX : (uint8_t)v;
}
static inline ptrdiff_t umig_f64_to_isize(double x) {
    return sizeof(ptrdiff_t) == 8 ? (ptrdiff_t)umig_f64_to_i64(x) : (ptrdiff_t)umig_f64_to_i32(x);
}
static inline size_t umig_f64_to_usize(double x) {
    return sizeof(size_t) == 8 ? (size_t)umig_f64_to_u64(x) : (size_t)umig_f64_to_u32(x);
}

/* ---- Rust Strings (UTF-8 byte-slice compatible) ---- */
typedef struct UmigStr {
    char *data;
    size_t len;
    size_t cap;
} UmigStr;

static inline UmigStr umig_str_from_len(const char *s, size_t n) {
    char *buf = (char *)umig_xmalloc(n + 1);
    if (n > 0 && s) memcpy(buf, s, n);
    buf[n] = '\0';
    UmigStr out = { buf, n, n + 1 };
    return out;
}

static inline UmigStr umig_str_new(const char *s) {
    return umig_str_from_len(s ? s : "", s ? strlen(s) : 0);
}

static inline UmigStr umig_str_empty(void) {
    return umig_str_from_len("", 0);
}

static inline UmigStr umig_str_clone(UmigStr s) {
    return umig_str_from_len(s.data, s.len);
}

static inline UmigStr umig_str_concat(UmigStr a, UmigStr b) {
    size_t n = a.len + b.len;
    char *buf = (char *)umig_xmalloc(n + 1);
    if (a.len) memcpy(buf, a.data, a.len);
    if (b.len) memcpy(buf + a.len, b.data, b.len);
    buf[n] = '\0';
    UmigStr out = { buf, n, n + 1 };
    return out;
}

static inline void umig_str_push_str(UmigStr *a, UmigStr b) {
    size_t n = a->len + b.len;
    if (n + 1 > a->cap) {
        size_t ncap = a->cap ? a->cap * 2 : 16;
        while (ncap < n + 1) ncap *= 2;
        a->data = (char *)umig_xrealloc(a->data, ncap);
        a->cap = ncap;
    }
    if (b.len) memcpy(a->data + a->len, b.data, b.len);
    a->len = n;
    a->data[n] = '\0';
}

static inline void umig_str_push_char(UmigStr *a, uint32_t ch) {
    char tmp[4];
    size_t n = 0;
    if (ch <= 0x7Fu) { tmp[0] = (char)ch; n = 1; }
    else if (ch <= 0x7FFu) { tmp[0] = (char)(0xC0u | (ch >> 6)); tmp[1] = (char)(0x80u | (ch & 0x3Fu)); n = 2; }
    else if (ch <= 0xFFFFu) {
        tmp[0] = (char)(0xE0u | (ch >> 12));
        tmp[1] = (char)(0x80u | ((ch >> 6) & 0x3Fu));
        tmp[2] = (char)(0x80u | (ch & 0x3Fu));
        n = 3;
    } else {
        tmp[0] = (char)(0xF0u | (ch >> 18));
        tmp[1] = (char)(0x80u | ((ch >> 12) & 0x3Fu));
        tmp[2] = (char)(0x80u | ((ch >> 6) & 0x3Fu));
        tmp[3] = (char)(0x80u | (ch & 0x3Fu));
        n = 4;
    }
    UmigStr part = { tmp, n, n };
    umig_str_push_str(a, part);
}

static inline bool umig_str_eq(UmigStr a, UmigStr b) {
    return a.len == b.len && (a.len == 0 || memcmp(a.data, b.data, a.len) == 0);
}

static inline int umig_str_cmp(UmigStr a, UmigStr b) {
    size_t m = a.len < b.len ? a.len : b.len;
    int c = m ? memcmp(a.data, b.data, m) : 0;
    if (c != 0) return c;
    return a.len < b.len ? -1 : (a.len > b.len ? 1 : 0);
}

static inline UmigStr umig_str_min(UmigStr a, UmigStr b) {
    return umig_str_cmp(a, b) <= 0 ? a : b;
}

static inline UmigStr umig_str_max(UmigStr a, UmigStr b) {
    return umig_str_cmp(a, b) >= 0 ? a : b;
}

static inline size_t umig_str_len(UmigStr s) { return s.len; }
static inline bool umig_str_is_empty(UmigStr s) { return s.len == 0; }

static inline bool umig_str_starts_with(UmigStr s, UmigStr p) {
    return p.len <= s.len && (p.len == 0 || memcmp(s.data, p.data, p.len) == 0);
}

static inline bool umig_str_ends_with(UmigStr s, UmigStr p) {
    return p.len <= s.len && (p.len == 0 || memcmp(s.data + s.len - p.len, p.data, p.len) == 0);
}

static inline bool umig_str_contains(UmigStr s, UmigStr p) {
    if (p.len == 0) return true;
    if (p.len > s.len) return false;
    for (size_t i = 0; i + p.len <= s.len; ++i) {
        if (memcmp(s.data + i, p.data, p.len) == 0) return true;
    }
    return false;
}

static inline int64_t umig_str_find_idx(UmigStr s, UmigStr p) {
    if (p.len == 0) return 0;
    if (p.len > s.len) return -1;
    for (size_t i = 0; i + p.len <= s.len; ++i) {
        if (memcmp(s.data + i, p.data, p.len) == 0) return (int64_t)i;
    }
    return -1;
}

/* The number of bytes of the white space character that starts at p, 0 if there is none (Unicode White_Space). */
static inline size_t umig_space_at(const char *p, size_t n) {
    const unsigned char *u = (const unsigned char *)p;
    if (n && (u[0] == 32 || (u[0] >= 9 && u[0] <= 13))) return 1;
    if (n > 1 && u[0] == 0xC2 && (u[1] == 0x85 || u[1] == 0xA0)) return 2;
    if (n > 2) {
        unsigned c = ((unsigned)u[0] << 16) | ((unsigned)u[1] << 8) | u[2];
        if (c == 0xE19A80 || (c >= 0xE28080 && c <= 0xE2808A) || c == 0xE280A8 || c == 0xE280A9 || c == 0xE280AF || c == 0xE2819F || c == 0xE38080) return 3;
    }
    return 0;
}
static inline size_t umig_trim_from(UmigStr s) {
    size_t i = 0, k;
    while ((k = umig_space_at(s.data + i, s.len - i)) != 0) i += k;
    return i;
}
static inline size_t umig_trim_to(UmigStr s, size_t from) {
    size_t j = s.len, k;
    for (;;) {
        for (k = 1; k <= 3 && k <= j - from; ++k) if (umig_space_at(s.data + j - k, k) == k) break;
        if (k > 3 || k > j - from) return j;
        j -= k;
    }
}
static inline UmigStr umig_str_trim(UmigStr s) {
    size_t i = umig_trim_from(s);
    return umig_str_from_len(s.data + i, umig_trim_to(s, i) - i);
}
static inline void umig_ascii_only(UmigStr s, const char *what) {
    for (size_t i = 0; i < s.len; ++i) if ((unsigned char)s.data[i] >= 0x80) umig_trap(what);
}

static inline UmigStr umig_str_to_uppercase(UmigStr s) {
    umig_ascii_only(s, "to_uppercase of text that is not ASCII");
    UmigStr out = umig_str_from_len(s.data, s.len);
    for (size_t i = 0; i < out.len; ++i) out.data[i] = (char)toupper((unsigned char)out.data[i]);
    return out;
}

static inline UmigStr umig_str_to_lowercase(UmigStr s) {
    umig_ascii_only(s, "to_lowercase of text that is not ASCII");
    UmigStr out = umig_str_from_len(s.data, s.len);
    for (size_t i = 0; i < out.len; ++i) out.data[i] = (char)tolower((unsigned char)out.data[i]);
    return out;
}

static inline UmigStr umig_str_slice(UmigStr s, size_t a, size_t b) {
    if (a > b || b > s.len) umig_panic("byte index out of bounds");
    return umig_str_from_len(s.data + a, b - a);
}

static inline UmigStr umig_str_repeat(UmigStr s, size_t n) {
    size_t total = s.len * n;
    char *buf = (char *)umig_xmalloc(total + 1);
    for (size_t i = 0; i < n; ++i) {
        if (s.len) memcpy(buf + i * s.len, s.data, s.len);
    }
    buf[total] = '\0';
    UmigStr out = { buf, total, total + 1 };
    return out;
}

static inline UmigStr umig_str_replace(UmigStr s, UmigStr from, UmigStr to) {
    if (from.len == 0) {
        UmigStr out = umig_str_empty();
        umig_str_push_str(&out, to);
        for (size_t i = 0, n; i < s.len; i += n) {
            for (n = 1; i + n < s.len && ((unsigned char)s.data[i + n] & 0xC0) == 0x80; ++n) {}
            UmigStr ch = { s.data + i, n, n };
            umig_str_push_str(&out, ch);
            umig_str_push_str(&out, to);
        }
        return out;
    }
    UmigStr out = umig_str_empty();
    size_t i = 0;
    while (i < s.len) {
        if (i + from.len <= s.len && memcmp(s.data + i, from.data, from.len) == 0) {
            umig_str_push_str(&out, to);
            i += from.len;
        } else {
            UmigStr ch = { s.data + i, 1, 1 };
            umig_str_push_str(&out, ch);
            ++i;
        }
    }
    return out;
}

static inline bool umig_parse_i64(UmigStr s, int64_t *out) {
    if (s.len == 0) return false;
    if (isspace((unsigned char)s.data[0])) return false;
    char *end = NULL;
    errno = 0;
    long long v = strtoll(s.data, &end, 10);
    if (errno != 0 || end != s.data + s.len) return false;
    *out = (int64_t)v;
    return true;
}

static inline bool umig_parse_u64(UmigStr s, uint64_t *out) {
    if (s.len == 0) return false;
    if (isspace((unsigned char)s.data[0]) || s.data[0] == '-') return false;
    char *end = NULL;
    errno = 0;
    unsigned long long v = strtoull(s.data, &end, 10);
    if (errno != 0 || end != s.data + s.len) return false;
    *out = (uint64_t)v;
    return true;
}

static inline bool umig_parse_f64(UmigStr s, double *out) {
    if (s.len == 0) return false;
    if (isspace((unsigned char)s.data[0])) return false;
    char *end = NULL;
    errno = 0;
    double v = strtod(s.data, &end);
    if (errno != 0 || end != s.data + s.len) return false;
    *out = v;
    return true;
}

static inline bool umig_parse_bool(UmigStr s, bool *out) {
    if (umig_str_eq(s, umig_str_new("true"))) { *out = true; return true; }
    if (umig_str_eq(s, umig_str_new("false"))) { *out = false; return true; }
    return false;
}

/* ---- Formatting matching Rust Display ---- */
static inline UmigStr umig_fmt_i64(int64_t x) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRId64, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_u64(uint64_t x) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRIu64, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_hex(uint64_t x) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRIx64, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_HEX(uint64_t x) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRIX64, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_pad(UmigStr s, int width, char fill, char align) {
    if (width <= 0 || s.len >= (size_t)width) return s;
    size_t pad = (size_t)width - s.len;
    size_t left = 0, right = 0;
    if (align == '<') { right = pad; }
    else if (align == '^') { left = pad / 2; right = pad - left; }
    else { left = pad; }
    UmigStr out = umig_str_empty();
    for (size_t i = 0; i < left; ++i) umig_str_push_char(&out, (uint32_t)(unsigned char)fill);
    umig_str_push_str(&out, s);
    for (size_t i = 0; i < right; ++i) umig_str_push_char(&out, (uint32_t)(unsigned char)fill);
    return out;
}
static inline UmigStr umig_fmt_hex_padded(uint64_t x, int width, bool upper, bool zero_pad) {
    UmigStr raw = upper ? umig_fmt_HEX(x) : umig_fmt_hex(x);
    return width > 0 ? umig_fmt_pad(raw, width, zero_pad ? '0' : ' ', '>') : raw;
}
static inline UmigStr umig_fmt_oct_padded(uint64_t x, int width, bool zero_pad) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRIo64, x);
    UmigStr raw = umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
    return width > 0 ? umig_fmt_pad(raw, width, zero_pad ? '0' : ' ', '>') : raw;
}
static inline UmigStr umig_fmt_i64_padded(int64_t x, int width, bool zero_pad) {
    UmigStr raw = umig_fmt_i64(x);
    if (width <= 0 || raw.len >= (size_t)width) return raw;
    if (zero_pad && x < 0 && raw.data[0] == '-') {
        UmigStr mag = umig_str_from_len(raw.data + 1, raw.len - 1);
        UmigStr padded = umig_fmt_pad(mag, width - 1, '0', '>');
        UmigStr out = umig_str_new("-");
        umig_str_push_str(&out, padded);
        return out;
    }
    return umig_fmt_pad(raw, width, zero_pad ? '0' : ' ', '>');
}
static inline UmigStr umig_fmt_u64_padded(uint64_t x, int width, bool zero_pad) {
    UmigStr raw = umig_fmt_u64(x);
    return width > 0 ? umig_fmt_pad(raw, width, zero_pad ? '0' : ' ', '>') : raw;
}
static inline bool umig_u8_is_ascii_digit(uint8_t b) { return b >= '0' && b <= '9'; }
static inline bool umig_u8_is_ascii_alphabetic(uint8_t b) { return (b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z'); }
static inline bool umig_u8_is_ascii_alphanumeric(uint8_t b) { return umig_u8_is_ascii_alphabetic(b) || umig_u8_is_ascii_digit(b); }
static inline bool umig_u8_is_ascii_whitespace(uint8_t b) { return b == ' ' || b == '\t' || b == '\n' || b == '\r' || b == '\f'; }
static inline UmigStr umig_fmt_oct(uint64_t x) {
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%" PRIo64, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_bin(uint64_t x) {
    if (x == 0) return umig_str_new("0");
    char buf[68];
    int i = 0;
    while (x > 0) { buf[i++] = (char)('0' + (x & 1)); x >>= 1; }
    for (int a = 0, b = i - 1; a < b; ++a, --b) { char t = buf[a]; buf[a] = buf[b]; buf[b] = t; }
    return umig_str_from_len(buf, (size_t)i);
}
static inline UmigStr umig_fmt_bool(bool b) {
    return umig_str_new(b ? "true" : "false");
}
static inline UmigStr umig_fmt_char(uint32_t ch) {
    UmigStr s = umig_str_empty();
    umig_str_push_char(&s, ch);
    return s;
}
static inline size_t umig_shortest(char *out, double x, bool single) {
    /* The fewest digits that read back as the same number, written without an exponent, as Rust does. */
    char e[40], digits[24];
    int nd = 0;
    size_t n = 0;
    for (int p = 0; p < 17; ++p) {
        snprintf(e, sizeof(e), "%.*e", p, x);
        if (single ? strtof(e, NULL) == (float)x : strtod(e, NULL) == x) break;
    }
    const char *s = e;
    if (*s == '-') { out[n++] = '-'; ++s; }
    for (; *s && *s != 'e'; ++s) if (*s >= '0' && *s <= '9') digits[nd++] = *s;
    int point = atoi(s + 1) + 1;
    while (nd > 1 && digits[nd - 1] == '0') --nd;
    if (point <= 0) { out[n++] = '0'; out[n++] = '.'; }
    for (int i = point; i < 0; ++i) out[n++] = '0';
    for (int i = 0; i < nd || i < point; ++i) {
        if (i == point && point > 0) out[n++] = '.';
        out[n++] = i < nd ? digits[i] : '0';
    }
    return n;
}
static inline UmigStr umig_fmt_float(double x, bool single) {
    if (isnan(x)) return umig_str_new("NaN");
    if (isinf(x)) return umig_str_new(x > 0 ? "inf" : "-inf");
    if (x == 0.0) return umig_str_new(signbit(x) ? "-0" : "0");
    char buf[400];
    return umig_str_from_len(buf, umig_shortest(buf, x, single));
}
static inline UmigStr umig_fmt_f64(double x) { return umig_fmt_float(x, false); }
static inline UmigStr umig_fmt_f32(float x) { return umig_fmt_float((double)x, true); }
static inline UmigStr umig_fmt_f64_prec(double x, int prec) {
    if (isnan(x)) return umig_str_new("NaN");
    if (isinf(x)) return umig_str_new(x > 0 ? "inf" : "-inf");
    char buf[128];
    int n = snprintf(buf, sizeof(buf), "%.*f", prec, x);
    return umig_str_from_len(buf, n > 0 ? (size_t)n : 0);
}
static inline UmigStr umig_fmt_str(UmigStr s) { return umig_str_clone(s); }
static inline UmigStr umig_fmt_cstr(const char *s) { return umig_str_new(s); }
static inline UmigStr umig_fmt_debug_char(uint32_t c) {
    const char *esc = c == '\'' ? "\\'" : c == '\\' ? "\\\\" : c == '\n' ? "\\n" : c == '\r' ? "\\r" : c == '\t' ? "\\t" : c == 0 ? "\\0" : NULL;
    if (!esc && (c < 32 || c > 126)) umig_trap("{:?} of a character that is not printable ASCII");
    UmigStr s = umig_str_new("'");
    if (esc) umig_str_push_str(&s, umig_str_new(esc)); else umig_str_push_char(&s, c);
    umig_str_push_str(&s, umig_str_new("'"));
    return s;
}
/** {:?} writes 1.0 where {} writes 1. */
static inline UmigStr umig_fmt_debug_float(UmigStr s) {
    for (size_t i = 0; i < s.len; ++i) if (strchr(".eNi", s.data[i])) return s;
    umig_str_push_str(&s, umig_str_new(".0"));
    return s;
}
static inline UmigStr umig_fmt_debug_str(UmigStr s) {
    UmigStr out = umig_str_new("\"");
    for (size_t i = 0; i < s.len; ++i) {
        unsigned char c = (unsigned char)s.data[i];
        if (c == '"') umig_str_push_str(&out, umig_str_new("\\\""));
        else if (c == '\\') umig_str_push_str(&out, umig_str_new("\\\\"));
        else if (c == '\n') umig_str_push_str(&out, umig_str_new("\\n"));
        else if (c == '\r') umig_str_push_str(&out, umig_str_new("\\r"));
        else if (c == '\t') umig_str_push_str(&out, umig_str_new("\\t"));
        else umig_str_push_char(&out, c);
    }
    umig_str_push_str(&out, umig_str_new("\""));
    return out;
}

static inline UmigStr umig_fmt_join(int count, ...) {
    va_list ap;
    va_start(ap, count);
    UmigStr out = umig_str_empty();
    for (int i = 0; i < count; ++i) {
        UmigStr part = va_arg(ap, UmigStr);
        umig_str_push_str(&out, part);
    }
    va_end(ap);
    return out;
}

static inline void umig_print_str(UmigStr s) {
    if (s.len) fwrite(s.data, 1, s.len, stdout);
}
static inline void umig_println_str(UmigStr s) {
    umig_print_str(s);
    fputc('\n', stdout);
}
static inline void umig_eprintln_str(UmigStr s) {
    if (s.len) fwrite(s.data, 1, s.len, stderr);
    fputc('\n', stderr);
}

/* ---- Generic Option / Result / Vec / Map generators ---- */
#define UMIG_OPT_DECL(Name, T) \
    typedef struct Name { bool is_some; T val; } Name; \
    UMIG_OPT_FUNCS(Name, T)
#define UMIG_OPT_FUNCS(Name, T) \
    static inline Name Name##_some(T v) { Name o = { true, v }; return o; } \
    static inline Name Name##_none(void) { Name o; memset(&o, 0, sizeof(o)); return o; } \
    static inline T Name##_unwrap(Name o) { if (!o.is_some) umig_panic("called Option::unwrap() on a None value"); return o.val; } \
    static inline T Name##_unwrap_or(Name o, T d) { return o.is_some ? o.val : d; } \
    static inline T Name##_expect(Name o, UmigStr m) { if (!o.is_some) umig_panic(m.data); return o.val; }

#define UMIG_RES_DECL(Name, T, E) \
    typedef struct Name { bool is_ok; T ok; E err; } Name; \
    UMIG_RES_FUNCS(Name, T, E)
#define UMIG_RES_FUNCS(Name, T, E) \
    static inline Name Name##_ok(T v) { Name r; memset(&r, 0, sizeof(r)); r.is_ok = true; r.ok = v; return r; } \
    static inline Name Name##_err(E e) { Name r; memset(&r, 0, sizeof(r)); r.is_ok = false; r.err = e; return r; } \
    static inline T Name##_unwrap(Name r) { if (!r.is_ok) umig_panic("called Result::unwrap() on an Err value"); return r.ok; } \
    static inline T Name##_unwrap_or(Name r, T d) { return r.is_ok ? r.ok : d; } \
    static inline E Name##_unwrap_err(Name r) { if (r.is_ok) umig_panic("called Result::unwrap_err() on an Ok value"); return r.err; } \
    static inline T Name##_expect(Name r, UmigStr m) { if (!r.is_ok) umig_panic(m.data); return r.ok; }

#define UMIG_VEC_DECL(Name, T) \
    typedef struct Name { T *data; size_t len; size_t cap; } Name; \
    UMIG_VEC_FUNCS(Name, T)
#define UMIG_VEC_FUNCS(Name, T) \
    static inline Name Name##_new(void) { Name v = { NULL, 0, 0 }; return v; } \
    static inline void Name##_push(Name *v, T x) { \
        if (v->len == v->cap) { \
            size_t nc = v->cap ? v->cap * 2 : 8; \
            v->data = (T *)umig_xrealloc(v->data, nc * sizeof(T)); \
            v->cap = nc; \
        } \
        v->data[v->len++] = x; \
    } \
    static inline T *Name##_ref(Name *v, size_t i) { \
        if (i >= v->len) umig_panic("index out of bounds"); \
        return &v->data[i]; \
    } \
    static inline T Name##_get(Name v, size_t i) { \
        if (i >= v.len) umig_panic("index out of bounds"); \
        return v.data[i]; \
    } \
    static inline void Name##_set(Name *v, size_t i, T x) { \
        if (i >= v->len) umig_panic("index out of bounds"); \
        v->data[i] = x; \
    } \
    static inline T Name##_pop_raw(Name *v, bool *ok) { \
        if (v->len == 0) { if (ok) *ok = false; T z; memset(&z, 0, sizeof(z)); return z; } \
        if (ok) *ok = true; \
        return v->data[--v->len]; \
    } \
    static inline T Name##_remove(Name *v, size_t i) { \
        if (i >= v->len) umig_panic("removal index out of bounds"); \
        T x = v->data[i]; \
        if (i + 1 < v->len) memmove(v->data + i, v->data + i + 1, (v->len - i - 1) * sizeof(T)); \
        v->len--; \
        return x; \
    } \
    static inline void Name##_insert(Name *v, size_t i, T x) { \
        if (i > v->len) umig_panic("insertion index out of bounds"); \
        Name##_push(v, x); \
        if (i + 1 < v->len) memmove(v->data + i + 1, v->data + i, (v->len - i - 1) * sizeof(T)); \
        v->data[i] = x; \
    } \
    static inline void Name##_reverse(Name *v) { \
        for (size_t a = 0, b = v->len; a < b; ) { \
            --b; if (a >= b) break; \
            T t = v->data[a]; v->data[a] = v->data[b]; v->data[b] = t; ++a; \
        } \
    } \
    static inline void Name##_swap(Name *v, size_t a, size_t b) { \
        if (a >= v->len || b >= v->len) umig_panic("swap index out of bounds"); \
        T t = v->data[a]; v->data[a] = v->data[b]; v->data[b] = t; \
    } \
    static inline void Name##_clear(Name *v) { v->len = 0; } \
    static inline Name Name##_clone(Name v) { \
        Name c = Name##_new(); \
        for (size_t i = 0; i < v.len; ++i) Name##_push(&c, v.data[i]); \
        return c; \
    }

UMIG_OPT_DECL(UmigOptI64, int64_t)
UMIG_OPT_DECL(UmigOptI32, int32_t)
UMIG_OPT_DECL(UmigOptU64, uint64_t)
UMIG_OPT_DECL(UmigOptU32, uint32_t)
UMIG_OPT_DECL(UmigOptUsize, size_t)
UMIG_OPT_DECL(UmigOptF64, double)
UMIG_OPT_DECL(UmigOptBool, bool)
UMIG_OPT_DECL(UmigOptChar, uint32_t)
UMIG_OPT_DECL(UmigOptStr, UmigStr)

UMIG_RES_DECL(UmigResI64, int64_t, UmigStr)
UMIG_RES_DECL(UmigResI32, int32_t, UmigStr)
UMIG_RES_DECL(UmigResU64, uint64_t, UmigStr)
UMIG_RES_DECL(UmigResU32, uint32_t, UmigStr)
UMIG_RES_DECL(UmigResF64, double, UmigStr)
UMIG_RES_DECL(UmigResBool, bool, UmigStr)
UMIG_RES_DECL(UmigResStr, UmigStr, UmigStr)

UMIG_VEC_DECL(UmigVecI64, int64_t)
UMIG_VEC_DECL(UmigVecI32, int32_t)
UMIG_VEC_DECL(UmigVecU64, uint64_t)
UMIG_VEC_DECL(UmigVecU32, uint32_t)
UMIG_VEC_DECL(UmigVecU8, uint8_t)
UMIG_VEC_DECL(UmigVecUsize, size_t)
UMIG_VEC_DECL(UmigVecF64, double)
UMIG_VEC_DECL(UmigVecBool, bool)
UMIG_VEC_DECL(UmigVecChar, uint32_t)
UMIG_VEC_DECL(UmigVecStr, UmigStr)

static inline UmigVecU8 umig_str_as_bytes(UmigStr s) {
    UmigVecU8 v = UmigVecU8_new();
    for (size_t i = 0; i < s.len; ++i) UmigVecU8_push(&v, (uint8_t)s.data[i]);
    return v;
}

/* ---- Checked arithmetic returning Option ---- */
#define UMIG_DEF_CHECKED_SIGNED(Name, T, U, TMIN, TMAX, OptT) \
    static inline OptT umig_checked_add_##Name(T a, T b) { \
        if ((b > 0 && a > (T)(TMAX - b)) || (b < 0 && a < (T)(TMIN - b))) return OptT##_none(); \
        return OptT##_some((T)((U)a + (U)b)); \
    } \
    static inline OptT umig_checked_sub_##Name(T a, T b) { \
        if ((b < 0 && a > (T)(TMAX + b)) || (b > 0 && a < (T)(TMIN + b))) return OptT##_none(); \
        return OptT##_some((T)((U)a - (U)b)); \
    } \
    static inline OptT umig_checked_mul_##Name(T a, T b) { \
        if (a == 0 || b == 0) return OptT##_some((T)0); \
        if ((a == -1 && b == TMIN) || (b == -1 && a == TMIN)) return OptT##_none(); \
        T r = (T)(1U * (U)a * (U)b); \
        return r / b != a ? OptT##_none() : OptT##_some(r); \
    } \
    static inline OptT umig_checked_div_##Name(T a, T b) { \
        if (b == 0 || (a == TMIN && b == -1)) return OptT##_none(); \
        return OptT##_some((T)(a / b)); \
    } \
    static inline OptT umig_checked_rem_##Name(T a, T b) { \
        if (b == 0 || (a == TMIN && b == -1)) return OptT##_none(); \
        return OptT##_some((T)(a % b)); \
    }

#define UMIG_DEF_CHECKED_UNSIGNED(Name, U, UMAX, OptU) \
    static inline OptU umig_checked_add_##Name(U a, U b) { \
        return a > (U)(UMAX - b) ? OptU##_none() : OptU##_some((U)(a + b)); \
    } \
    static inline OptU umig_checked_sub_##Name(U a, U b) { \
        return a < b ? OptU##_none() : OptU##_some((U)(a - b)); \
    } \
    static inline OptU umig_checked_mul_##Name(U a, U b) { \
        return (a != 0 && b > (U)(UMAX / a)) ? OptU##_none() : OptU##_some((U)(1U * a * b)); \
    } \
    static inline OptU umig_checked_div_##Name(U a, U b) { \
        return b == 0 ? OptU##_none() : OptU##_some((U)(a / b)); \
    } \
    static inline OptU umig_checked_rem_##Name(U a, U b) { \
        return b == 0 ? OptU##_none() : OptU##_some((U)(a % b)); \
    }

UMIG_DEF_CHECKED_SIGNED(i32, int32_t, uint32_t, INT32_MIN, INT32_MAX, UmigOptI32)
UMIG_DEF_CHECKED_SIGNED(i64, int64_t, uint64_t, INT64_MIN, INT64_MAX, UmigOptI64)
UMIG_DEF_CHECKED_UNSIGNED(u32, uint32_t, UINT32_MAX, UmigOptU32)
UMIG_DEF_CHECKED_UNSIGNED(u64, uint64_t, UINT64_MAX, UmigOptU64)
UMIG_DEF_CHECKED_UNSIGNED(usize, size_t, SIZE_MAX, UmigOptUsize)

/* ---- Rust byte-array endian helpers ---- */
static inline UmigVecU8 umig_to_le_bytes_u16(uint16_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[2]; umig_store16_le(b, v);
    for (int i = 0; i < 2; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline UmigVecU8 umig_to_be_bytes_u16(uint16_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[2]; umig_store16_be(b, v);
    for (int i = 0; i < 2; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline UmigVecU8 umig_to_le_bytes_u32(uint32_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[4]; umig_store32_le(b, v);
    for (int i = 0; i < 4; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline UmigVecU8 umig_to_be_bytes_u32(uint32_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[4]; umig_store32_be(b, v);
    for (int i = 0; i < 4; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline UmigVecU8 umig_to_le_bytes_u64(uint64_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[8]; umig_store64_le(b, v);
    for (int i = 0; i < 8; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline UmigVecU8 umig_to_be_bytes_u64(uint64_t v) {
    UmigVecU8 o = UmigVecU8_new(); uint8_t b[8]; umig_store64_be(b, v);
    for (int i = 0; i < 8; ++i) UmigVecU8_push(&o, b[i]); return o;
}
static inline uint16_t umig_from_le_bytes_u16(UmigVecU8 v) { if (v.len != 2) umig_panic("expected 2 bytes"); return umig_load16_le(v.data); }
static inline uint16_t umig_from_be_bytes_u16(UmigVecU8 v) { if (v.len != 2) umig_panic("expected 2 bytes"); return umig_load16_be(v.data); }
static inline int16_t umig_from_le_bytes_i16(UmigVecU8 v) { return (int16_t)umig_from_le_bytes_u16(v); }
static inline int16_t umig_from_be_bytes_i16(UmigVecU8 v) { return (int16_t)umig_from_be_bytes_u16(v); }
static inline uint32_t umig_from_le_bytes_u32(UmigVecU8 v) { if (v.len != 4) umig_panic("expected 4 bytes"); return umig_load32_le(v.data); }
static inline uint32_t umig_from_be_bytes_u32(UmigVecU8 v) { if (v.len != 4) umig_panic("expected 4 bytes"); return umig_load32_be(v.data); }
static inline int32_t umig_from_le_bytes_i32(UmigVecU8 v) { return (int32_t)umig_from_le_bytes_u32(v); }
static inline int32_t umig_from_be_bytes_i32(UmigVecU8 v) { return (int32_t)umig_from_be_bytes_u32(v); }
static inline uint64_t umig_from_le_bytes_u64(UmigVecU8 v) { if (v.len != 8) umig_panic("expected 8 bytes"); return umig_load64_le(v.data); }
static inline uint64_t umig_from_be_bytes_u64(UmigVecU8 v) { if (v.len != 8) umig_panic("expected 8 bytes"); return umig_load64_be(v.data); }
static inline int64_t umig_from_le_bytes_i64(UmigVecU8 v) { return (int64_t)umig_from_le_bytes_u64(v); }
static inline int64_t umig_from_be_bytes_i64(UmigVecU8 v) { return (int64_t)umig_from_be_bytes_u64(v); }

/* ---- Additional String & Vec helpers (Eurydice-inspired) ---- */
static inline UmigStr umig_str_trim_start(UmigStr s) {
    size_t i = umig_trim_from(s);
    return umig_str_from_len(s.data + i, s.len - i);
}
static inline UmigStr umig_str_trim_end(UmigStr s) {
    return umig_str_from_len(s.data, umig_trim_to(s, 0));
}
static inline UmigOptStr umig_str_strip_prefix(UmigStr s, UmigStr p) {
    if (!umig_str_starts_with(s, p)) return UmigOptStr_none();
    return UmigOptStr_some(umig_str_from_len(s.data + p.len, s.len - p.len));
}
static inline UmigOptStr umig_str_strip_suffix(UmigStr s, UmigStr p) {
    if (!umig_str_ends_with(s, p)) return UmigOptStr_none();
    return UmigOptStr_some(umig_str_from_len(s.data, s.len - p.len));
}
static inline UmigOptUsize umig_str_find_opt(UmigStr s, UmigStr p) {
    int64_t idx = umig_str_find_idx(s, p);
    return idx < 0 ? UmigOptUsize_none() : UmigOptUsize_some((size_t)idx);
}
static inline size_t umig_str_chars_count(UmigStr s) {
    size_t c = 0;
    for (size_t i = 0; i < s.len; ++i) {
        if (((unsigned char)s.data[i] & 0xC0u) != 0x80u) ++c;
    }
    return c;
}
#define UMIG_VEC_EXTRA(Name, T, OptT, EqExpr) \
    static inline OptT Name##_pop(Name *v) { \
        bool ok = false; T x = Name##_pop_raw(v, &ok); \
        return ok ? OptT##_some(x) : OptT##_none(); \
    } \
    static inline void Name##_resize(Name *v, size_t new_len, T val) { \
        if (new_len <= v->len) { v->len = new_len; return; } \
        while (v->len < new_len) Name##_push(v, val); \
    } \
    static inline void Name##_extend(Name *v, Name other) { \
        for (size_t i = 0; i < other.len; ++i) Name##_push(v, other.data[i]); \
    } \
    static inline void Name##_copy_from_slice(Name *dst, Name src) { \
        if (dst->len != src.len) umig_panic("source slice length does not match destination slice length"); \
        if (src.len > 0) memcpy(dst->data, src.data, src.len * sizeof(T)); \
    } \
    static inline bool Name##_contains(Name v, T x) { \
        for (size_t i = 0; i < v.len; ++i) { T a = v.data[i]; if (EqExpr) return true; } \
        return false; \
    } \
    static inline void Name##_dedup(Name *v) { \
        if (v->len <= 1) return; \
        size_t w = 1; \
        for (size_t i = 1; i < v->len; ++i) { \
            T a = v->data[w - 1], x = v->data[i]; \
            if (!(EqExpr)) v->data[w++] = v->data[i]; \
        } \
        v->len = w; \
    }

UMIG_VEC_EXTRA(UmigVecI64, int64_t, UmigOptI64, (a == x))
UMIG_VEC_EXTRA(UmigVecI32, int32_t, UmigOptI32, (a == x))
UMIG_VEC_EXTRA(UmigVecU64, uint64_t, UmigOptU64, (a == x))
UMIG_VEC_EXTRA(UmigVecU32, uint32_t, UmigOptU32, (a == x))
UMIG_VEC_EXTRA(UmigVecUsize, size_t, UmigOptUsize, (a == x))
UMIG_VEC_EXTRA(UmigVecStr, UmigStr, UmigOptStr, umig_str_eq(a, x))
UMIG_VEC_EXTRA(UmigVecF64, double, UmigOptF64, (a == x))
UMIG_VEC_EXTRA(UmigVecBool, bool, UmigOptBool, (a == x))
UMIG_VEC_EXTRA(UmigVecChar, uint32_t, UmigOptChar, (a == x))
static inline bool umig_no_eq(void) { umig_panic("unmapped comparison of compound values"); return false; }

static inline UmigVecChar umig_str_chars(UmigStr s) {
    UmigVecChar out = UmigVecChar_new();
    for (size_t i = 0; i < s.len; ) {
        const unsigned char *p = (const unsigned char *)s.data + i;
        int more = p[0] < 0x80 ? 0 : p[0] < 0xE0 ? 1 : p[0] < 0xF0 ? 2 : 3;
        uint32_t c = more == 0 ? p[0] : (uint32_t)(p[0] & (0x3F >> more));
        for (int k = 1; k <= more; ++k) c = (c << 6) | (p[k] & 0x3F);
        UmigVecChar_push(&out, c);
        i += (size_t)more + 1;
    }
    return out;
}
static inline UmigVecStr umig_str_split_whitespace(UmigStr s) {
    UmigVecStr out = UmigVecStr_new();
    for (size_t i = 0; i < s.len; ) {
        if ((unsigned char)s.data[i] >= 0x80) umig_trap("split_whitespace of text that is not ASCII");
        if (strchr(" \t\n\v\f\r", s.data[i]) && s.data[i]) { ++i; continue; }
        size_t from = i;
        while (i < s.len && (unsigned char)s.data[i] < 0x80 && !(s.data[i] && strchr(" \t\n\v\f\r", s.data[i]))) ++i;
        UmigVecStr_push(&out, umig_str_from_len(s.data + from, i - from));
    }
    return out;
}
static inline UmigVecStr umig_str_split(UmigStr s, UmigStr sep) {
    UmigVecStr out = UmigVecStr_new();
    if (sep.len == 0) {
        UmigVecStr_push(&out, umig_str_empty());
        for (size_t i = 0; i < s.len; ++i) UmigVecStr_push(&out, umig_str_from_len(s.data + i, 1));
        UmigVecStr_push(&out, umig_str_empty());
        return out;
    }
    size_t start = 0;
    size_t i = 0;
    while (i + sep.len <= s.len) {
        if (memcmp(s.data + i, sep.data, sep.len) == 0) {
            UmigVecStr_push(&out, umig_str_from_len(s.data + start, i - start));
            i += sep.len;
            start = i;
        } else {
            ++i;
        }
    }
    UmigVecStr_push(&out, umig_str_from_len(s.data + start, s.len - start));
    return out;
}

static inline UmigStr umig_vec_str_join(UmigVecStr v, UmigStr sep) {
    UmigStr out = umig_str_empty();
    for (size_t i = 0; i < v.len; ++i) {
        if (i > 0) umig_str_push_str(&out, sep);
        umig_str_push_str(&out, v.data[i]);
    }
    return out;
}

static inline UmigResI64 umig_str_parse_i64(UmigStr s) {
    int64_t v = 0;
    if (umig_parse_i64(s, &v)) return UmigResI64_ok(v);
    return UmigResI64_err(umig_str_new("invalid digit found in string"));
}
static inline UmigResF64 umig_str_parse_f64(UmigStr s) {
    double v = 0;
    if (umig_parse_f64(s, &v)) return UmigResF64_ok(v);
    return UmigResF64_err(umig_str_new("invalid float literal"));
}
static inline UmigResBool umig_str_parse_bool(UmigStr s) {
    bool v = false;
    if (umig_parse_bool(s, &v)) return UmigResBool_ok(v);
    return UmigResBool_err(umig_str_new("provided string was not `true` or `false`"));
}

/* ---- Deterministic insertion-ordered Maps (str->i64, str->str, i64->i64, i64->str) ---- */
#define UMIG_MAP_DECL(Name, K, V, EqFn, OptV) \
    typedef struct Name##Entry { K key; V val; } Name##Entry; \
    typedef struct Name { Name##Entry *entries; size_t len; size_t cap; } Name; \
    static inline Name Name##_new(void) { Name m = { NULL, 0, 0 }; return m; } \
    static inline bool Name##_contains(Name m, K k) { \
        for (size_t i = 0; i < m.len; ++i) if (EqFn(m.entries[i].key, k)) return true; \
        return false; \
    } \
    static inline OptV Name##_get(Name m, K k) { \
        for (size_t i = 0; i < m.len; ++i) if (EqFn(m.entries[i].key, k)) return OptV##_some(m.entries[i].val); \
        return OptV##_none(); \
    } \
    static inline V Name##_at(Name m, K k) { \
        for (size_t i = 0; i < m.len; ++i) if (EqFn(m.entries[i].key, k)) return m.entries[i].val; \
        umig_panic("key not found in map"); \
        V none; memset(&none, 0, sizeof(none)); return none; \
    } \
    static inline V Name##_get_or(Name m, K k, V d) { \
        for (size_t i = 0; i < m.len; ++i) if (EqFn(m.entries[i].key, k)) return m.entries[i].val; \
        return d; \
    } \
    static inline OptV Name##_insert(Name *m, K k, V v) { \
        for (size_t i = 0; i < m->len; ++i) { \
            if (EqFn(m->entries[i].key, k)) { \
                V prev = m->entries[i].val; \
                m->entries[i].val = v; \
                return OptV##_some(prev); \
            } \
        } \
        if (m->len == m->cap) { \
            size_t nc = m->cap ? m->cap * 2 : 8; \
            m->entries = (Name##Entry *)umig_xrealloc(m->entries, nc * sizeof(Name##Entry)); \
            m->cap = nc; \
        } \
        m->entries[m->len].key = k; \
        m->entries[m->len].val = v; \
        m->len++; \
        return OptV##_none(); \
    } \
    static inline OptV Name##_remove(Name *m, K k) { \
        for (size_t i = 0; i < m->len; ++i) { \
            if (EqFn(m->entries[i].key, k)) { \
                V prev = m->entries[i].val; \
                if (i + 1 < m->len) memmove(m->entries + i, m->entries + i + 1, (m->len - i - 1) * sizeof(Name##Entry)); \
                m->len--; \
                return OptV##_some(prev); \
            } \
        } \
        return OptV##_none(); \
    } \
    static inline void Name##_clear(Name *m) { m->len = 0; }

static inline bool umig_eq_i64(int64_t a, int64_t b) { return a == b; }
static inline bool umig_eq_i32(int32_t a, int32_t b) { return a == b; }
static inline bool umig_eq_u64(uint64_t a, uint64_t b) { return a == b; }
static inline bool umig_eq_u32(uint32_t a, uint32_t b) { return a == b; }

UMIG_MAP_DECL(UmigMapStrI64, UmigStr, int64_t, umig_str_eq, UmigOptI64)
UMIG_MAP_DECL(UmigMapStrStr, UmigStr, UmigStr, umig_str_eq, UmigOptStr)
UMIG_MAP_DECL(UmigMapI64I64, int64_t, int64_t, umig_eq_i64, UmigOptI64)
UMIG_MAP_DECL(UmigMapI64Str, int64_t, UmigStr, umig_eq_i64, UmigOptStr)

/* ---- Sorting helpers for common scalar Vecs ---- */
static inline int umig_cmp_i64_q(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}
static inline int umig_cmp_i32_q(const void *a, const void *b) {
    int32_t x = *(const int32_t *)a, y = *(const int32_t *)b;
    return (x > y) - (x < y);
}
static inline int umig_cmp_u64_q(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}
static inline int umig_cmp_u32_q(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}
static inline int umig_cmp_str_q(const void *a, const void *b) {
    return umig_str_cmp(*(const UmigStr *)a, *(const UmigStr *)b);
}
static inline void UmigVecI64_sort(UmigVecI64 *v) { if (v->len > 1) qsort(v->data, v->len, sizeof(int64_t), umig_cmp_i64_q); }
static inline void UmigVecI32_sort(UmigVecI32 *v) { if (v->len > 1) qsort(v->data, v->len, sizeof(int32_t), umig_cmp_i32_q); }
static inline void UmigVecU64_sort(UmigVecU64 *v) { if (v->len > 1) qsort(v->data, v->len, sizeof(uint64_t), umig_cmp_u64_q); }
static inline void UmigVecU32_sort(UmigVecU32 *v) { if (v->len > 1) qsort(v->data, v->len, sizeof(uint32_t), umig_cmp_u32_q); }
static inline void UmigVecStr_sort(UmigVecStr *v) { if (v->len > 1) qsort(v->data, v->len, sizeof(UmigStr), umig_cmp_str_q); }

#ifdef __cplusplus
}
#endif

#endif /* UMIG_RUST_RT_H */
