// Standalone header-only C++17 runtime for `umig rust-cpp` (Rust 2021 semantics).
//
// Panics exit with status 101; unmapped stdlib traps exit with status 70.
// All arithmetic and bitwise helpers preserve exact Rust bit-width semantics.
#ifndef UMIG_RUST_RT_HPP
#define UMIG_RUST_RT_HPP

#include <algorithm>
#include <cctype>
#include <cerrno>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

namespace umig_rs {

[[noreturn]] inline void panic(const std::string &msg = "explicit panic") {
    std::fprintf(stderr, "thread 'main' panicked at %s\n", msg.c_str());
    std::fflush(stderr);
    std::exit(101);
}

[[noreturn]] inline void trap(const std::string &msg = "unsupported") {
    std::fprintf(stderr, "umig trap (unmapped Rust stdlib): %s\n", msg.c_str());
    std::fflush(stderr);
    std::exit(70);
}

template <typename T = std::int64_t>
[[noreturn]] inline T trap_val(const std::string &msg = "unsupported") {
    trap(msg);
}

// ---- Checked / wrapping / saturating arithmetic ----
template <typename T>
inline T add_checked(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if ((b > 0 && a > std::numeric_limits<T>::max() - b) ||
            (b < 0 && a < std::numeric_limits<T>::min() - b)) {
            panic("attempt to add with overflow");
        }
        return static_cast<T>(static_cast<U>(a) + static_cast<U>(b));
    } else {
        if (a > std::numeric_limits<T>::max() - b) {
            panic("attempt to add with overflow");
        }
        return static_cast<T>(a + b);
    }
}

template <typename T>
inline T sub_checked(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if ((b < 0 && a > std::numeric_limits<T>::max() + b) ||
            (b > 0 && a < std::numeric_limits<T>::min() + b)) {
            panic("attempt to subtract with overflow");
        }
        return static_cast<T>(static_cast<U>(a) - static_cast<U>(b));
    } else {
        if (a < b) panic("attempt to subtract with overflow");
        return static_cast<T>(a - b);
    }
}

template <typename T>
inline T mul_checked(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if (a == 0 || b == 0) return static_cast<T>(0);
    if constexpr (std::is_signed_v<T>) {
        if ((a == -1 && b == std::numeric_limits<T>::min()) ||
            (b == -1 && a == std::numeric_limits<T>::min())) {
            panic("attempt to multiply with overflow");
        }
        T r = static_cast<T>(1U * static_cast<U>(a) * static_cast<U>(b));
        if (static_cast<T>(r / b) != a) panic("attempt to multiply with overflow");
        return r;
    } else {
        if (b > std::numeric_limits<T>::max() / a) panic("attempt to multiply with overflow");
        return static_cast<T>(1U * a * b);
    }
}

template <typename T>
inline T div_checked(T a, T b) {
    if (b == 0) panic("attempt to divide by zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) {
            panic("attempt to divide with overflow");
        }
    }
    return static_cast<T>(a / b);
}

template <typename T>
inline T rem_checked(T a, T b) {
    if (b == 0) panic("attempt to calculate the remainder with a divisor of zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) {
            panic("attempt to calculate the remainder with overflow");
        }
    }
    return static_cast<T>(a % b);
}

template <typename T>
inline T neg_checked(T a) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min()) panic("attempt to negate with overflow");
        return static_cast<T>(U{0} - static_cast<U>(a));
    } else {
        return static_cast<T>(U{0} - static_cast<U>(a));
    }
}

template <typename T>
inline T shl_checked(T a, std::uint32_t s) {
    constexpr std::uint32_t bits = sizeof(T) * 8;
    if (s >= bits) panic("attempt to shift left with overflow");
    using U = std::make_unsigned_t<T>;
    return static_cast<T>(static_cast<U>(a) << s);
}

template <typename T>
inline T shr_checked(T a, std::uint32_t s) {
    constexpr std::uint32_t bits = sizeof(T) * 8;
    if (s >= bits) panic("attempt to shift right with overflow");
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if (a >= 0) return static_cast<T>(static_cast<U>(a) >> s);
        return static_cast<T>(static_cast<U>(~(static_cast<U>(~static_cast<U>(a)) >> s)));
    } else {
        return static_cast<T>(a >> s);
    }
}

template <typename T>
inline T wrapping_add(T a, T b) {
    using U = std::make_unsigned_t<T>;
    return static_cast<T>(static_cast<U>(a) + static_cast<U>(b));
}
template <typename T>
inline T wrapping_sub(T a, T b) {
    using U = std::make_unsigned_t<T>;
    return static_cast<T>(static_cast<U>(a) - static_cast<U>(b));
}
template <typename T>
inline T wrapping_mul(T a, T b) {
    using U = std::make_unsigned_t<T>;
    return static_cast<T>(1U * static_cast<U>(a) * static_cast<U>(b));
}
template <typename T>
inline T wrapping_neg(T a) {
    using U = std::make_unsigned_t<T>;
    return static_cast<T>(U{0} - static_cast<U>(a));
}
template <typename T>
inline T wrapping_shl(T a, std::uint32_t s) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t mask = sizeof(T) * 8 - 1;
    return static_cast<T>(static_cast<U>(a) << (s & mask));
}
template <typename T>
inline T wrapping_shr(T a, std::uint32_t s) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t mask = sizeof(T) * 8 - 1;
    std::uint32_t k = s & mask;
    if constexpr (std::is_signed_v<T>) {
        if (a >= 0) return static_cast<T>(static_cast<U>(a) >> k);
        return static_cast<T>(static_cast<U>(~(static_cast<U>(~static_cast<U>(a)) >> k)));
    } else {
        return static_cast<T>(a >> k);
    }
}

template <typename T>
inline T saturating_add(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if (b > 0 && a > std::numeric_limits<T>::max() - b) return std::numeric_limits<T>::max();
        if (b < 0 && a < std::numeric_limits<T>::min() - b) return std::numeric_limits<T>::min();
        return static_cast<T>(static_cast<U>(a) + static_cast<U>(b));
    } else {
        return (a > std::numeric_limits<T>::max() - b) ? std::numeric_limits<T>::max() : static_cast<T>(a + b);
    }
}
template <typename T>
inline T saturating_sub(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if (b < 0 && a > std::numeric_limits<T>::max() + b) return std::numeric_limits<T>::max();
        if (b > 0 && a < std::numeric_limits<T>::min() + b) return std::numeric_limits<T>::min();
        return static_cast<T>(static_cast<U>(a) - static_cast<U>(b));
    } else {
        return a < b ? T{0} : static_cast<T>(a - b);
    }
}
template <typename T>
inline T saturating_mul(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if (a == 0 || b == 0) return T{0};
    if constexpr (std::is_signed_v<T>) {
        if ((a == -1 && b == std::numeric_limits<T>::min()) ||
            (b == -1 && a == std::numeric_limits<T>::min())) {
            return std::numeric_limits<T>::max();
        }
        T r = static_cast<T>(1U * static_cast<U>(a) * static_cast<U>(b));
        if (static_cast<T>(r / b) != a) {
            return ((a > 0) == (b > 0)) ? std::numeric_limits<T>::max() : std::numeric_limits<T>::min();
        }
        return r;
    } else {
        return (b > std::numeric_limits<T>::max() / a) ? std::numeric_limits<T>::max() : static_cast<T>(1U * a * b);
    }
}

template <typename T>
inline T pow_int(T base, std::uint32_t exp) {
    T acc = 1;
    T b = base;
    while (exp > 0) {
        if (exp & 1u) acc = mul_checked(acc, b);
        exp >>= 1;
        if (exp > 0) b = mul_checked(b, b);
    }
    return acc;
}
template <typename T>
inline T wrapping_pow(T base, std::uint32_t exp) {
    using U = std::make_unsigned_t<T>;
    U acc = 1;
    U b = static_cast<U>(base);
    while (exp > 0) {
        if (exp & 1u) acc = static_cast<U>(1U * acc * b);
        exp >>= 1;
        if (exp > 0) b = static_cast<U>(1U * b * b);
    }
    return static_cast<T>(acc);
}

template <typename T>
inline std::optional<T> checked_add(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if ((b > 0 && a > std::numeric_limits<T>::max() - b) ||
            (b < 0 && a < std::numeric_limits<T>::min() - b)) return std::nullopt;
        return static_cast<T>(static_cast<U>(a) + static_cast<U>(b));
    } else {
        if (a > std::numeric_limits<T>::max() - b) return std::nullopt;
        return static_cast<T>(a + b);
    }
}
template <typename T>
inline std::optional<T> checked_sub(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if constexpr (std::is_signed_v<T>) {
        if ((b < 0 && a > std::numeric_limits<T>::max() + b) ||
            (b > 0 && a < std::numeric_limits<T>::min() + b)) return std::nullopt;
        return static_cast<T>(static_cast<U>(a) - static_cast<U>(b));
    } else {
        if (a < b) return std::nullopt;
        return static_cast<T>(a - b);
    }
}
template <typename T>
inline std::optional<T> checked_mul(T a, T b) {
    using U = std::make_unsigned_t<T>;
    if (a == 0 || b == 0) return T{0};
    if constexpr (std::is_signed_v<T>) {
        if ((a == -1 && b == std::numeric_limits<T>::min()) ||
            (b == -1 && a == std::numeric_limits<T>::min())) return std::nullopt;
        T r = static_cast<T>(1U * static_cast<U>(a) * static_cast<U>(b));
        if (static_cast<T>(r / b) != a) return std::nullopt;
        return r;
    } else {
        if (b > std::numeric_limits<T>::max() / a) return std::nullopt;
        return static_cast<T>(1U * a * b);
    }
}
template <typename T>
inline std::optional<T> checked_div(T a, T b) {
    if (b == 0) return std::nullopt;
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) return std::nullopt;
    }
    return static_cast<T>(a / b);
}

// ---- Exact-width bitwise intrinsics ----
template <typename T>
inline std::uint32_t leading_zeros(T x) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t bits = sizeof(T) * 8;
    U v = static_cast<U>(x);
    if (v == 0) return bits;
    std::uint32_t n = 0;
    U mask = static_cast<U>(U{1} << (bits - 1));
    while ((v & mask) == 0) { ++n; v = static_cast<U>(v << 1); }
    return n;
}
template <typename T>
inline std::uint32_t trailing_zeros(T x) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t bits = sizeof(T) * 8;
    U v = static_cast<U>(x);
    if (v == 0) return bits;
    std::uint32_t n = 0;
    while ((v & U{1}) == 0) { ++n; v = static_cast<U>(v >> 1); }
    return n;
}
template <typename T>
inline std::uint32_t count_ones(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    std::uint32_t n = 0;
    while (v) { n += static_cast<std::uint32_t>(v & U{1}); v = static_cast<U>(v >> 1); }
    return n;
}
template <typename T>
inline std::uint32_t count_zeros(T x) { return static_cast<std::uint32_t>(sizeof(T) * 8) - count_ones(x); }
template <typename T>
inline std::uint32_t leading_ones(T x) {
    using U = std::make_unsigned_t<T>;
    return leading_zeros<U>(static_cast<U>(~static_cast<U>(x)));
}
template <typename T>
inline std::uint32_t trailing_ones(T x) {
    using U = std::make_unsigned_t<T>;
    return trailing_zeros<U>(static_cast<U>(~static_cast<U>(x)));
}
template <typename T>
inline T rotate_left(T x, std::uint32_t n) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t bits = sizeof(T) * 8;
    U v = static_cast<U>(x);
    std::uint32_t k = n & (bits - 1);
    return static_cast<T>(k == 0 ? v : ((v << k) | (v >> (bits - k))));
}
template <typename T>
inline T rotate_right(T x, std::uint32_t n) {
    using U = std::make_unsigned_t<T>;
    constexpr std::uint32_t bits = sizeof(T) * 8;
    U v = static_cast<U>(x);
    std::uint32_t k = n & (bits - 1);
    return static_cast<T>(k == 0 ? v : ((v >> k) | (v << (bits - k))));
}
template <typename T>
inline T swap_bytes(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    U r = 0;
    for (std::size_t i = 0; i < sizeof(T); ++i) {
        r = static_cast<U>((r << 8) | (v & U{0xFF}));
        v = static_cast<U>(v >> 8);
    }
    return static_cast<T>(r);
}
template <typename T>
inline T reverse_bits(T x) {
    using U = std::make_unsigned_t<T>;
    constexpr std::size_t bits = sizeof(T) * 8;
    U v = static_cast<U>(x);
    U r = 0;
    for (std::size_t i = 0; i < bits; ++i) {
        r = static_cast<U>((r << 1) | (v & U{1}));
        v = static_cast<U>(v >> 1);
    }
    return static_cast<T>(r);
}

template <typename T>
inline T abs_checked(T x) {
    if constexpr (std::is_signed_v<T>) {
        if (x == std::numeric_limits<T>::min()) panic("attempt to negate with overflow");
        return x < 0 ? static_cast<T>(-x) : x;
    } else {
        return x;
    }
}

template <typename T>
inline T div_euclid(T a, T b) {
    if (b == 0) panic("attempt to divide by zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) panic("attempt to divide with overflow");
        T q = static_cast<T>(a / b);
        T r = static_cast<T>(a % b);
        if (r < 0) q = static_cast<T>(b > 0 ? q - 1 : q + 1);
        return q;
    } else {
        return static_cast<T>(a / b);
    }
}

template <typename T>
inline T rem_euclid(T a, T b) {
    if (b == 0) panic("attempt to calculate the remainder with a divisor of zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) panic("attempt to calculate the remainder with overflow");
        T r = static_cast<T>(a % b);
        if (r < 0) r = static_cast<T>(b > 0 ? r + b : r - b);
        return r;
    } else {
        return static_cast<T>(a % b);
    }
}

template <typename T>
inline std::make_unsigned_t<T> abs_diff(T a, T b) {
    using U = std::make_unsigned_t<T>;
    return a >= b ? static_cast<U>(static_cast<U>(a) - static_cast<U>(b))
                  : static_cast<U>(static_cast<U>(b) - static_cast<U>(a));
}

template <typename T>
inline T signum(T a) {
    if constexpr (std::is_signed_v<T>) return static_cast<T>((a > 0) - (a < 0));
    return a > 0 ? T{1} : T{0};
}

template <typename T>
inline bool is_power_of_two(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    return v != 0 && (v & static_cast<U>(v - 1)) == 0;
}

template <typename T>
inline std::uint32_t ilog2(T x) {
    if (x <= 0) panic("argument of integer logarithm must be positive");
    return static_cast<std::uint32_t>(sizeof(T) * 8 - 1) - leading_zeros<T>(x);
}

template <typename T>
inline T next_power_of_two(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    if (v <= 1) return T{1};
    std::uint32_t lz = leading_zeros<U>(static_cast<U>(v - 1));
    if (lz == 0) panic("attempt to add with overflow");
    return static_cast<T>(U{1} << (sizeof(T) * 8 - lz));
}

template <typename T>
inline T saturating_pow(T base, std::uint32_t exp) {
    T acc = 1; T b = base;
    while (exp > 0) {
        if (exp & 1u) acc = saturating_mul<T>(acc, b);
        exp >>= 1;
        if (exp > 0) b = saturating_mul<T>(b, b);
    }
    return acc;
}

template <typename T>
inline T saturating_neg(T a) {
    if constexpr (std::is_signed_v<T>) {
        return a == std::numeric_limits<T>::min() ? std::numeric_limits<T>::max() : static_cast<T>(-a);
    }
    return T{0};
}

template <typename T>
inline T wrapping_div(T a, T b) {
    if (b == 0) panic("attempt to divide by zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) return std::numeric_limits<T>::min();
    }
    return static_cast<T>(a / b);
}

template <typename T>
inline T wrapping_rem(T a, T b) {
    if (b == 0) panic("attempt to calculate the remainder with a divisor of zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == -1) return T{0};
    }
    return static_cast<T>(a % b);
}

template <typename T>
inline T wrapping_abs(T a) {
    if constexpr (std::is_signed_v<T>) {
        return a == std::numeric_limits<T>::min() ? std::numeric_limits<T>::min() : (a < 0 ? static_cast<T>(-a) : a);
    }
    return a;
}

// ---- Portable unaligned endian helpers (from FStarLang/karamel & AeneasVerif/eurydice, Apache-2.0/MIT) ----
inline bool host_is_le() {
    std::uint16_t one = 1;
    std::uint8_t b = 0;
    std::memcpy(&b, &one, 1);
    return b == 1;
}
template <typename T>
inline std::vector<std::uint8_t> to_le_bytes(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    std::vector<std::uint8_t> out(sizeof(T));
    for (std::size_t i = 0; i < sizeof(T); ++i) out[i] = static_cast<std::uint8_t>((v >> (i * 8)) & U{0xFF});
    return out;
}
template <typename T>
inline std::vector<std::uint8_t> to_be_bytes(T x) {
    using U = std::make_unsigned_t<T>;
    U v = static_cast<U>(x);
    std::vector<std::uint8_t> out(sizeof(T));
    for (std::size_t i = 0; i < sizeof(T); ++i) out[sizeof(T) - 1 - i] = static_cast<std::uint8_t>((v >> (i * 8)) & U{0xFF});
    return out;
}
template <typename T>
inline T from_le_bytes(const std::vector<std::uint8_t> &b) {
    if (b.size() != sizeof(T)) panic("invalid byte slice length for from_le_bytes");
    using U = std::make_unsigned_t<T>;
    U v = 0;
    for (std::size_t i = 0; i < sizeof(T); ++i) v = static_cast<U>(v | (static_cast<U>(b[i]) << (i * 8)));
    return static_cast<T>(v);
}
template <typename T>
inline T from_be_bytes(const std::vector<std::uint8_t> &b) {
    if (b.size() != sizeof(T)) panic("invalid byte slice length for from_be_bytes");
    using U = std::make_unsigned_t<T>;
    U v = 0;
    for (std::size_t i = 0; i < sizeof(T); ++i) v = static_cast<U>((v << 8) | static_cast<U>(b[i]));
    return static_cast<T>(v);
}
inline std::uint32_t f32_to_bits(float x) { std::uint32_t b; std::memcpy(&b, &x, 4); return b; }
inline float f32_from_bits(std::uint32_t b) { float x; std::memcpy(&x, &b, 4); return x; }
inline std::uint64_t f64_to_bits(double x) { std::uint64_t b; std::memcpy(&b, &x, 8); return b; }
inline double f64_from_bits(std::uint64_t b) { double x; std::memcpy(&x, &b, 8); return x; }

template <typename T>
inline T clamp(T x, T lo, T hi) {
    if (lo > hi) panic("min > max in clamp");
    return x < lo ? lo : (x > hi ? hi : x);
}

// ---- Rust 1.45+ saturating float-to-int casts ----
template <typename Dst, typename Src>
inline Dst float_to_int(Src x) {
    if (std::isnan(x)) return static_cast<Dst>(0);
    double d = static_cast<double>(x);
    if constexpr (std::is_unsigned_v<Dst>) {
        if (d <= 0.0) return static_cast<Dst>(0);
        if constexpr (sizeof(Dst) == 8) {
            if (d >= 18446744073709551616.0) return std::numeric_limits<Dst>::max();
            return static_cast<Dst>(static_cast<std::uint64_t>(d));
        } else {
            double hi = static_cast<double>(std::numeric_limits<Dst>::max());
            if (d >= hi) return std::numeric_limits<Dst>::max();
            return static_cast<Dst>(d);
        }
    } else {
        if constexpr (sizeof(Dst) == 8) {
            if (d >= 9223372036854775808.0) return std::numeric_limits<Dst>::max();
            if (d <= -9223372036854775808.0) return std::numeric_limits<Dst>::min();
            return static_cast<Dst>(static_cast<std::int64_t>(d));
        } else {
            double hi = static_cast<double>(std::numeric_limits<Dst>::max());
            double lo = static_cast<double>(std::numeric_limits<Dst>::min());
            if (d >= hi) return std::numeric_limits<Dst>::max();
            if (d <= lo) return std::numeric_limits<Dst>::min();
            return static_cast<Dst>(d);
        }
    }
}

/// Thrown by `?` inside an expression and caught by the function that it returns from.
template <typename T>
struct EarlyReturn { T value; };

// ---- Result<T, E> ----
template <typename T, typename E = std::string>
struct Result {
    bool ok_flag = false;
    T ok_val{};
    E err_val{};

    static Result Ok(T v) { Result r; r.ok_flag = true; r.ok_val = std::move(v); return r; }
    static Result Err(E e) { Result r; r.ok_flag = false; r.err_val = std::move(e); return r; }
    bool is_ok() const { return ok_flag; }
    bool is_err() const { return !ok_flag; }
    T unwrap() const { if (!ok_flag) panic("called Result::unwrap() on an Err value"); return ok_val; }
    E unwrap_err() const { if (ok_flag) panic("called Result::unwrap_err() on an Ok value"); return err_val; }
    T unwrap_or(T d) const { return ok_flag ? ok_val : std::move(d); }
    T expect(const std::string &m) const { if (!ok_flag) panic(m); return ok_val; }
    std::optional<T> ok() const { return ok_flag ? std::optional<T>(ok_val) : std::nullopt; }
    std::optional<E> err() const { return ok_flag ? std::nullopt : std::optional<E>(err_val); }
};

template <typename T>
inline T opt_unwrap(const std::optional<T> &o) {
    if (!o.has_value()) panic("called Option::unwrap() on a None value");
    return *o;
}
template <typename T>
inline T opt_expect(const std::optional<T> &o, const std::string &m) {
    if (!o.has_value()) panic(m);
    return *o;
}
template <typename T>
inline T opt_unwrap_or(const std::optional<T> &o, T d) {
    return o.has_value() ? *o : std::move(d);
}

// ---- Vec & Slice helpers ----
template <typename T>
inline T &vec_at(std::vector<T> &v, std::size_t i) {
    if (i >= v.size()) panic("index out of bounds");
    return v[i];
}
template <typename T>
inline const T &vec_at(const std::vector<T> &v, std::size_t i) {
    if (i >= v.size()) panic("index out of bounds");
    return v[i];
}
template <typename T>
inline std::optional<T> vec_pop(std::vector<T> &v) {
    if (v.empty()) return std::nullopt;
    T x = std::move(v.back());
    v.pop_back();
    return x;
}
template <typename T>
inline T vec_remove(std::vector<T> &v, std::size_t i) {
    if (i >= v.size()) panic("removal index out of bounds");
    T x = std::move(v[i]);
    v.erase(v.begin() + static_cast<std::ptrdiff_t>(i));
    return x;
}
template <typename T>
inline void vec_insert(std::vector<T> &v, std::size_t i, T x) {
    if (i > v.size()) panic("insertion index out of bounds");
    v.insert(v.begin() + static_cast<std::ptrdiff_t>(i), std::move(x));
}
template <typename T>
inline std::vector<T> vec_slice(const std::vector<T> &v, std::size_t a, std::size_t b) {
    if (a > b || b > v.size()) panic("slice index out of bounds");
    return std::vector<T>(v.begin() + static_cast<std::ptrdiff_t>(a),
                          v.begin() + static_cast<std::ptrdiff_t>(b));
}
template <typename T>
inline bool vec_contains(const std::vector<T> &v, const T &x) {
    return std::find(v.begin(), v.end(), x) != v.end();
}
template <typename T>
inline void vec_sort(std::vector<T> &v) { std::sort(v.begin(), v.end()); }
template <typename T>
inline void vec_reverse(std::vector<T> &v) { std::reverse(v.begin(), v.end()); }
template <typename T>
inline void vec_resize(std::vector<T> &v, std::size_t n, T val) { v.resize(n, std::move(val)); }
template <typename T>
inline void vec_dedup(std::vector<T> &v) { v.erase(std::unique(v.begin(), v.end()), v.end()); }
template <typename T>
inline void vec_extend(std::vector<T> &v, const std::vector<T> &other) {
    v.insert(v.end(), other.begin(), other.end());
}
template <typename T>
inline void vec_copy_from_slice(std::vector<T> &dst, const std::vector<T> &src) {
    if (dst.size() != src.size()) panic("source slice length does not match destination slice length");
    std::copy(src.begin(), src.end(), dst.begin());
}

// ---- String helpers ----
// The number of bytes of the white space character that starts at p, 0 if there is none (Unicode White_Space).
inline std::size_t space_at(const char *p, std::size_t n) {
    const auto *u = reinterpret_cast<const unsigned char *>(p);
    if (n && (u[0] == 32 || (u[0] >= 9 && u[0] <= 13))) return 1;
    if (n > 1 && u[0] == 0xC2 && (u[1] == 0x85 || u[1] == 0xA0)) return 2;
    if (n > 2) {
        const unsigned c = (static_cast<unsigned>(u[0]) << 16) | (static_cast<unsigned>(u[1]) << 8) | u[2];
        if (c == 0xE19A80 || (c >= 0xE28080 && c <= 0xE2808A) || c == 0xE280A8 || c == 0xE280A9 || c == 0xE280AF || c == 0xE2819F || c == 0xE38080) return 3;
    }
    return 0;
}
inline std::string str_trim_start(const std::string &s) {
    std::size_t i = 0;
    while (const std::size_t k = space_at(s.data() + i, s.size() - i)) i += k;
    return s.substr(i);
}
inline std::string str_trim_end(const std::string &s) {
    std::size_t j = s.size();
    for (bool more = true; more;) {
        more = false;
        for (std::size_t k = 1; k <= 3 && k <= j && !more; ++k)
            if (space_at(s.data() + j - k, k) == k) { j -= k; more = true; }
    }
    return s.substr(0, j);
}
inline std::string str_trim(const std::string &s) { return str_trim_end(str_trim_start(s)); }
inline void ascii_only(const std::string &s, const char *what) {
    for (const char c : s) if (static_cast<unsigned char>(c) >= 0x80) trap(what);
}
inline std::optional<std::string> str_strip_prefix(const std::string &s, const std::string &p) {
    if (p.size() <= s.size() && s.compare(0, p.size(), p) == 0) return s.substr(p.size());
    return std::nullopt;
}
inline std::optional<std::string> str_strip_suffix(const std::string &s, const std::string &p) {
    if (p.size() <= s.size() && s.compare(s.size() - p.size(), p.size(), p) == 0) return s.substr(0, s.size() - p.size());
    return std::nullopt;
}
inline std::size_t str_chars_count(const std::string &s) {
    std::size_t c = 0;
    for (unsigned char b : s) if ((b & 0xC0u) != 0x80u) ++c;
    return c;
}
inline std::string str_to_upper(std::string s) {
    ascii_only(s, "to_uppercase of text that is not ASCII");
    for (char &c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    return s;
}
inline std::string str_to_lower(std::string s) {
    ascii_only(s, "to_lowercase of text that is not ASCII");
    for (char &c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}
inline bool str_starts_with(const std::string &s, const std::string &p) {
    return p.size() <= s.size() && s.compare(0, p.size(), p) == 0;
}
inline bool str_ends_with(const std::string &s, const std::string &p) {
    return p.size() <= s.size() && s.compare(s.size() - p.size(), p.size(), p) == 0;
}
inline bool str_contains(const std::string &s, const std::string &p) {
    return s.find(p) != std::string::npos;
}
inline std::optional<std::size_t> str_find(const std::string &s, const std::string &p) {
    auto pos = s.find(p);
    return pos == std::string::npos ? std::nullopt : std::optional<std::size_t>(pos);
}
inline std::string str_replace(const std::string &s, const std::string &from, const std::string &to) {
    if (from.empty()) {
        std::string out = to;
        for (std::size_t i = 0; i < s.size(); ++i) {
            out.push_back(s[i]);
            if (i + 1 == s.size() || (static_cast<unsigned char>(s[i + 1]) & 0xC0) != 0x80) out += to;
        }
        return out;
    }
    std::string out;
    std::size_t pos = 0;
    while (pos < s.size()) {
        auto idx = s.find(from, pos);
        if (idx == std::string::npos) { out.append(s, pos, s.size() - pos); break; }
        out.append(s, pos, idx - pos);
        out += to;
        pos = idx + from.size();
    }
    return out;
}
inline std::string str_repeat(const std::string &s, std::size_t n) {
    std::string out;
    out.reserve(s.size() * n);
    for (std::size_t i = 0; i < n; ++i) out += s;
    return out;
}
inline std::string str_slice(const std::string &s, std::size_t a, std::size_t b) {
    if (a > b || b > s.size()) panic("byte index out of bounds");
    return s.substr(a, b - a);
}
inline std::vector<std::string> str_split(const std::string &s, const std::string &sep) {
    std::vector<std::string> out;
    if (sep.empty()) {
        out.push_back("");
        for (std::size_t i = 0; i < s.size(); ++i) out.push_back(s.substr(i, 1));
        out.push_back("");
        return out;
    }
    std::size_t pos = 0;
    while (true) {
        auto idx = s.find(sep, pos);
        if (idx == std::string::npos) { out.push_back(s.substr(pos)); break; }
        out.push_back(s.substr(pos, idx - pos));
        pos = idx + sep.size();
    }
    return out;
}
inline std::string str_join(const std::vector<std::string> &v, const std::string &sep) {
    std::string out;
    for (std::size_t i = 0; i < v.size(); ++i) {
        if (i > 0) out += sep;
        out += v[i];
    }
    return out;
}
inline Result<std::int64_t, std::string> parse_i64(const std::string &s) {
    if (s.empty() || std::isspace(static_cast<unsigned char>(s[0])))
        return Result<std::int64_t, std::string>::Err("invalid digit found in string");
    char *end = nullptr;
    errno = 0;
    long long v = std::strtoll(s.c_str(), &end, 10);
    if (errno != 0 || end != s.c_str() + s.size())
        return Result<std::int64_t, std::string>::Err("invalid digit found in string");
    return Result<std::int64_t, std::string>::Ok(static_cast<std::int64_t>(v));
}
inline Result<double, std::string> parse_f64(const std::string &s) {
    if (s.empty() || std::isspace(static_cast<unsigned char>(s[0])))
        return Result<double, std::string>::Err("invalid float literal");
    char *end = nullptr;
    errno = 0;
    double v = std::strtod(s.c_str(), &end);
    if (errno != 0 || end != s.c_str() + s.size())
        return Result<double, std::string>::Err("invalid float literal");
    return Result<double, std::string>::Ok(v);
}
inline Result<bool, std::string> parse_bool(const std::string &s) {
    if (s == "true") return Result<bool, std::string>::Ok(true);
    if (s == "false") return Result<bool, std::string>::Ok(false);
    return Result<bool, std::string>::Err("provided string was not `true` or `false`");
}

// ---- Formatting matching Rust Display/Debug ----
inline std::string fmt_display(bool b) { return b ? "true" : "false"; }
inline std::string fmt_display(const std::string &s) { return s; }
inline std::string fmt_display(const char *s) { return s ? std::string(s) : std::string(); }
inline std::string fmt_display(std::string_view s) { return std::string(s); }
inline std::string fmt_display(char c) { return std::string(1, c); }
inline std::size_t shortest(char *out, double x, bool single) {
    /* The fewest digits that read back as the same number, written without an exponent, as Rust does. */
    char e[40], digits[24];
    int nd = 0;
    std::size_t n = 0;
    for (int p = 0; p < 17; ++p) {
        std::snprintf(e, sizeof(e), "%.*e", p, x);
        if (single ? std::strtof(e, nullptr) == static_cast<float>(x) : std::strtod(e, nullptr) == x) break;
    }
    const char *s = e;
    if (*s == '-') { out[n++] = '-'; ++s; }
    for (; *s && *s != 'e'; ++s) if (*s >= '0' && *s <= '9') digits[nd++] = *s;
    int point = std::atoi(s + 1) + 1;
    while (nd > 1 && digits[nd - 1] == '0') --nd;
    if (point <= 0) { out[n++] = '0'; out[n++] = '.'; }
    for (int i = point; i < 0; ++i) out[n++] = '0';
    for (int i = 0; i < nd || i < point; ++i) {
        if (i == point && point > 0) out[n++] = '.';
        out[n++] = i < nd ? digits[i] : '0';
    }
    return n;
}
inline std::string fmt_float(double x, bool single) {
    if (std::isnan(x)) return "NaN";
    if (std::isinf(x)) return x > 0 ? "inf" : "-inf";
    if (x == 0.0) return std::signbit(x) ? "-0" : "0";
    char buf[400];
    return std::string(buf, shortest(buf, x, single));
}
inline std::string fmt_display(double x) { return fmt_float(x, false); }
inline std::string fmt_display(float x) { return fmt_float(static_cast<double>(x), true); }
template <typename T>
inline std::enable_if_t<std::is_integral_v<T>, std::string> fmt_display(T v) {
    if constexpr (sizeof(T) == 1 && std::is_signed_v<T>) return std::to_string(static_cast<int>(v));
    else if constexpr (sizeof(T) == 1) return std::to_string(static_cast<unsigned>(v));
    else return std::to_string(v);
}
inline std::string fmt_char_u32(std::uint32_t ch) {
    std::string out;
    if (ch <= 0x7Fu) out.push_back(static_cast<char>(ch));
    else if (ch <= 0x7FFu) {
        out.push_back(static_cast<char>(0xC0u | (ch >> 6)));
        out.push_back(static_cast<char>(0x80u | (ch & 0x3Fu)));
    } else if (ch <= 0xFFFFu) {
        out.push_back(static_cast<char>(0xE0u | (ch >> 12)));
        out.push_back(static_cast<char>(0x80u | ((ch >> 6) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | (ch & 0x3Fu)));
    } else {
        out.push_back(static_cast<char>(0xF0u | (ch >> 18)));
        out.push_back(static_cast<char>(0x80u | ((ch >> 12) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | ((ch >> 6) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | (ch & 0x3Fu)));
    }
    return out;
}
inline std::string fmt_pad(std::string s, int width, char fill = ' ', char align = '>') {
    if (width <= 0 || static_cast<int>(s.size()) >= width) return s;
    std::size_t pad = static_cast<std::size_t>(width) - s.size();
    std::size_t left = 0, right = 0;
    if (align == '<') right = pad;
    else if (align == '^') { left = pad / 2; right = pad - left; }
    else left = pad;
    return std::string(left, fill) + s + std::string(right, fill);
}
template <typename T>
inline std::string fmt_hex(T x, bool upper = false, int width = 0, bool zero_pad = false) {
    std::uint64_t v = static_cast<std::uint64_t>(static_cast<std::make_unsigned_t<T>>(x));
    char buf[32];
    std::snprintf(buf, sizeof(buf), upper ? "%llX" : "%llx", static_cast<unsigned long long>(v));
    std::string raw(buf);
    return width > 0 ? fmt_pad(std::move(raw), width, zero_pad ? '0' : ' ', '>') : raw;
}
template <typename T>
inline std::string fmt_oct(T x, int width = 0, bool zero_pad = false) {
    std::uint64_t v = static_cast<std::uint64_t>(static_cast<std::make_unsigned_t<T>>(x));
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%llo", static_cast<unsigned long long>(v));
    std::string raw(buf);
    return width > 0 ? fmt_pad(std::move(raw), width, zero_pad ? '0' : ' ', '>') : raw;
}
template <typename T>
inline std::string fmt_bin(T x, int width = 0, bool zero_pad = false) {
    std::uint64_t v = static_cast<std::uint64_t>(static_cast<std::make_unsigned_t<T>>(x));
    std::string s;
    if (v == 0) s = "0";
    else {
        while (v > 0) { s.push_back(static_cast<char>('0' + (v & 1u))); v >>= 1; }
        std::reverse(s.begin(), s.end());
    }
    return width > 0 ? fmt_pad(std::move(s), width, zero_pad ? '0' : ' ', '>') : s;
}
template <typename T>
inline std::string fmt_int_spec(T x, int width, bool zero_pad, char fill = ' ', char align = '>') {
    std::string raw = fmt_display(x);
    if (width <= 0 || static_cast<int>(raw.size()) >= width) return raw;
    if (zero_pad && align == '>' && !raw.empty() && raw[0] == '-') {
        return "-" + fmt_pad(raw.substr(1), width - 1, '0', '>');
    }
    return fmt_pad(std::move(raw), width, zero_pad ? '0' : fill, align);
}
inline std::vector<std::uint8_t> str_as_bytes(const std::string &s) {
    return std::vector<std::uint8_t>(s.begin(), s.end());
}
inline Result<std::string, std::string> str_from_utf8(const std::vector<std::uint8_t> &b) {
    return Result<std::string, std::string>::Ok(std::string(b.begin(), b.end()));
}
inline std::string str_slice_from(const std::string &s, std::size_t lo) {
    if (lo > s.size()) panic("string slice index out of bounds");
    return s.substr(lo);
}
inline std::string str_slice_to(const std::string &s, std::size_t hi) {
    if (hi > s.size()) panic("string slice index out of bounds");
    return s.substr(0, hi);
}
template <typename T>
inline std::vector<T> vec_slice_from(const std::vector<T> &v, std::size_t lo) {
    if (lo > v.size()) panic("slice index out of bounds");
    return std::vector<T>(v.begin() + static_cast<std::ptrdiff_t>(lo), v.end());
}
template <typename T>
inline std::vector<T> vec_slice_to(const std::vector<T> &v, std::size_t hi) {
    if (hi > v.size()) panic("slice index out of bounds");
    return std::vector<T>(v.begin(), v.begin() + static_cast<std::ptrdiff_t>(hi));
}
template <typename T, typename KeyFn>
inline void vec_sort_by_key(std::vector<T> &v, KeyFn fn) {
    std::stable_sort(v.begin(), v.end(), [&](const T &a, const T &b) { return fn(a) < fn(b); });
}
template <typename T, typename E, typename Fn>
inline auto map_err(const Result<T, E> &r, Fn fn) -> Result<T, decltype(fn(r.err_val))> {
    using E2 = decltype(fn(r.err_val));
    if (r.is_ok()) return Result<T, E2>::Ok(r.ok_val);
    return Result<T, E2>::Err(fn(r.err_val));
}
inline bool is_ascii_digit(std::uint8_t b) { return b >= '0' && b <= '9'; }
inline bool is_ascii_alphabetic(std::uint8_t b) { return (b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z'); }
inline bool is_ascii_alphanumeric(std::uint8_t b) { return is_ascii_alphabetic(b) || is_ascii_digit(b); }
inline bool is_ascii_whitespace(std::uint8_t b) { return b == ' ' || b == '\t' || b == '\n' || b == '\r' || b == '\f'; }
inline std::string fmt_prec(double x, int prec) {
    if (std::isnan(x)) return "NaN";
    if (std::isinf(x)) return x > 0 ? "inf" : "-inf";
    char buf[128];
    std::snprintf(buf, sizeof(buf), "%.*f", prec, x);
    return std::string(buf);
}
inline std::string fmt_debug(const std::string &s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        if (c == '"') out += "\\\"";
        else if (c == '\\') out += "\\\\";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else out.push_back(static_cast<char>(c));
    }
    out.push_back('"');
    return out;
}
inline std::string fmt_debug(const char *s) { return fmt_debug(std::string(s ? s : "")); }
template <typename T>
inline std::string fmt_debug(const std::optional<T> &o) {
    if (!o.has_value()) return "None";
    return "Some(" + fmt_debug(*o) + ")";
}
template <typename T, typename E>
inline std::string fmt_debug(const Result<T, E> &r) {
    if (r.is_ok()) return "Ok(" + fmt_debug(r.ok_val) + ")";
    return "Err(" + fmt_debug(r.err_val) + ")";
}
template <typename T>
inline std::string fmt_debug(const std::vector<T> &v) {
    std::string out = "[";
    for (std::size_t i = 0; i < v.size(); ++i) {
        if (i > 0) out += ", ";
        out += fmt_debug(v[i]);
    }
    out.push_back(']');
    return out;
}
template <typename T>
inline std::enable_if_t<std::is_arithmetic_v<T> || std::is_same_v<T, bool>, std::string> fmt_debug(T v) {
    return fmt_display(v);
}

inline void println(const std::string &s) { std::cout << s << '\n'; }
inline void print(const std::string &s) { std::cout << s; }
inline void eprintln(const std::string &s) { std::cerr << s << '\n'; }

}  // namespace umig_rs

#endif  // UMIG_RUST_RT_HPP
