#ifndef UMIG_PY_RT_HPP
#define UMIG_PY_RT_HPP

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <exception>
#include <functional>
#include <iostream>
#include <limits>
#include <memory>
#include <optional>
#include <sstream>
#include <string>
#include <tuple>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

// ---- trap & exceptions -----------------------------------------------------

struct PyTrap : std::exception {
    std::string why;
    explicit PyTrap(std::string w) : why(std::move(w)) {}
    const char* what() const noexcept override { return why.c_str(); }
};

[[noreturn]] inline void py_trap(const std::string& why) {
    throw PyTrap(why);
}

inline std::string py_text_repr(const std::string& s);

struct PyObject : std::enable_shared_from_this<PyObject> {
    virtual ~PyObject() = default;
    virtual std::string py_type_name_() const { return "object"; }
    virtual std::string str_() const { return repr_(); }
    virtual std::string repr_() const { py_trap("the address of an object"); }
    virtual bool has_eq_() const { return false; }
    virtual bool eq_obj_(const std::shared_ptr<PyObject>& other) const { return this == other.get(); }
    virtual bool lt_obj_(const std::shared_ptr<PyObject>&) const { py_trap("ordering of objects without __lt__"); }
    virtual int64_t hash_() const {
        py_trap("hash of an object without __hash__");
    }
};

struct BaseException : PyObject {
    std::string msg;
    BaseException() = default;
    explicit BaseException(std::string m) : msg(std::move(m)) {}
    std::string py_type_name_() const override { return "BaseException"; }
    std::string str_() const override { return msg; }
    virtual bool is_key_error_() const { return false; }
    std::string repr_() const override {
        if (msg.empty()) return py_type_name_() + "()";
        return py_type_name_() + "(" + (is_key_error_() ? msg : py_text_repr(msg)) + ")";
    }
    template <typename E = BaseException>
    static std::shared_ptr<E> create(const std::string& m = "") {
        auto made = std::make_shared<E>();
        made->msg = m;
        return made;
    }
};

#define PY_DEFINE_EXC(Name, Base) \
    struct Name : Base { \
        using Base::Base; \
        std::string py_type_name_() const override { return #Name; } \
        static std::shared_ptr<Name> create(const std::string& m = "") { \
            auto made = std::make_shared<Name>(); \
            made->msg = m; \
            return made; \
        } \
    };

struct Exception : BaseException {
    using BaseException::BaseException;
    std::string py_type_name_() const override { return "Exception"; }
    static std::shared_ptr<Exception> create(const std::string& m = "") {
        auto made = std::make_shared<Exception>();
        made->msg = m;
        return made;
    }
};
struct SystemExit : BaseException {
    int64_t code = 0;
    using BaseException::BaseException;
    std::string py_type_name_() const override { return "SystemExit"; }
    static std::shared_ptr<SystemExit> create(const std::string& m = "") {
        auto made = std::make_shared<SystemExit>();
        made->msg = m;
        return made;
    }
};
PY_DEFINE_EXC(KeyboardInterrupt, BaseException)
PY_DEFINE_EXC(ArithmeticError, Exception)
PY_DEFINE_EXC(ZeroDivisionError, ArithmeticError)
PY_DEFINE_EXC(OverflowError, ArithmeticError)
PY_DEFINE_EXC(LookupError, Exception)
PY_DEFINE_EXC(IndexError, LookupError)
struct KeyError : LookupError {
    using LookupError::LookupError;
    std::string py_type_name_() const override { return "KeyError"; }
    bool is_key_error_() const override { return true; }
    static std::shared_ptr<KeyError> create(const std::string& m = "") {
        auto made = std::make_shared<KeyError>();
        made->msg = m;
        return made;
    }
};
PY_DEFINE_EXC(ValueError, Exception)
PY_DEFINE_EXC(UnicodeError, ValueError)
PY_DEFINE_EXC(TypeError, Exception)
PY_DEFINE_EXC(AttributeError, Exception)
PY_DEFINE_EXC(RuntimeError, Exception)
PY_DEFINE_EXC(NotImplementedError, RuntimeError)
PY_DEFINE_EXC(RecursionError, RuntimeError)
PY_DEFINE_EXC(AssertionError, Exception)
PY_DEFINE_EXC(StopIteration, Exception)
PY_DEFINE_EXC(NameError, Exception)
PY_DEFINE_EXC(UnboundLocalError, NameError)
PY_DEFINE_EXC(OSError, Exception)
PY_DEFINE_EXC(EOFError, Exception)
PY_DEFINE_EXC(SyntaxError, Exception)

inline std::shared_ptr<BaseException> py_caught(const std::shared_ptr<BaseException>& e) { return e; }
inline void py_set_message(const std::shared_ptr<BaseException>& e, const std::string& text) { e->msg = text; }
inline std::string py_error_message(const std::shared_ptr<BaseException>& e) { return e->msg; }
inline std::string py_error_str(const std::shared_ptr<BaseException>& e) { return e->str_(); }
inline std::string py_error_repr(const std::shared_ptr<BaseException>& e) { return e->BaseException::repr_(); }
inline std::string py_class_name(const std::shared_ptr<PyObject>& o) { return o ? o->py_type_name_() : "NoneType"; }

[[noreturn]] inline void py_sys_exit(int64_t code) {
    auto e = SystemExit::create("");
    e->code = static_cast<int64_t>(static_cast<uint8_t>(code));
    throw std::static_pointer_cast<BaseException>(e);
}

[[noreturn]] inline void py_sys_exit_message(const std::string& text) {
    auto e = SystemExit::create(text);
    e->code = 1;
    throw std::static_pointer_cast<BaseException>(e);
}

// ---- cells & optionals -----------------------------------------------------

template <typename T>
struct PyCell {
    T v;
    PyCell() : v{} {}
    explicit PyCell(T val) : v(std::move(val)) {}
};

template <typename T>
inline bool py_is_some(const std::optional<T>& o) { return o.has_value(); }
template <typename T>
inline bool py_is_some(const std::shared_ptr<T>& p) { return p != nullptr; }
inline bool py_is_some(std::nullptr_t) { return false; }

template <typename T>
inline T py_unwrap(const std::optional<T>& o) {
    if (!o.has_value()) py_trap("None was used as a value");
    return *o;
}
template <typename T>
inline std::shared_ptr<T> py_unwrap(const std::shared_ptr<T>& p) {
    if (!p) py_trap("None was used as a value");
    return p;
}

template <typename T>
inline T py_or_else(const std::optional<T>& o, const T& other) { return o.has_value() ? *o : other; }
template <typename T>
inline std::shared_ptr<T> py_or_else(const std::shared_ptr<T>& p, const std::shared_ptr<T>& other) { return p ? p : other; }
inline std::string py_str_coalesce(const std::optional<std::string>& o, const std::string& other) { return o.has_value() ? *o : other; }

template <typename T>
inline T py_bound(const std::optional<T>& o, const std::string& name) {
    if (!o.has_value()) throw std::static_pointer_cast<BaseException>(
        UnboundLocalError::create("cannot access local variable '" + name + "' where it is not associated with a value"));
    return *o;
}
template <typename T>
inline std::shared_ptr<T> py_bound(const std::shared_ptr<T>& p, const std::string& name) {
    if (!p) throw std::static_pointer_cast<BaseException>(
        UnboundLocalError::create("cannot access local variable '" + name + "' where it is not associated with a value"));
    return p;
}

template <typename T>
inline bool py_always(const T&) { return true; }

// ---- core container types --------------------------------------------------

struct PyBytes {
    std::vector<uint8_t> items;
    PyBytes() = default;
    explicit PyBytes(std::vector<uint8_t> v) : items(std::move(v)) {}
    bool operator==(const PyBytes& o) const { return items == o.items; }
    bool operator!=(const PyBytes& o) const { return items != o.items; }
    bool operator<(const PyBytes& o) const { return items < o.items; }
};

template <typename T>
using PyList = std::shared_ptr<std::vector<T>>;

template <typename T>
using PyDeque = std::shared_ptr<std::deque<T>>;

template <typename T>
struct PyVTuple {
    std::shared_ptr<const std::vector<T>> items;
    PyVTuple() : items(std::make_shared<std::vector<T>>()) {}
    explicit PyVTuple(std::vector<T> v) : items(std::make_shared<std::vector<T>>(std::move(v))) {}
    size_t size() const { return items ? items->size() : 0; }
    const T& operator[](size_t i) const { return (*items)[i]; }
};

inline PyBytes py_bytes(std::vector<uint8_t> items) { return PyBytes(std::move(items)); }
inline PyBytes py_bytes(std::initializer_list<int64_t> items) {
    std::vector<uint8_t> out;
    out.reserve(items.size());
    for (int64_t x : items) out.push_back(static_cast<uint8_t>(x));
    return PyBytes(std::move(out));
}

template <typename T>
inline PyList<T> py_list_make(std::vector<T> items) {
    return std::make_shared<std::vector<T>>(std::move(items));
}

template <typename T>
inline PyVTuple<T> py_vtuple(std::vector<T> items) {
    return PyVTuple<T>(std::move(items));
}

template <typename T>
struct PyIterState {
    std::function<std::optional<T>()> next_fn;
};

template <typename T>
struct PyIter {
    std::shared_ptr<PyIterState<T>> state;
    PyIter() : state(std::make_shared<PyIterState<T>>()) {}
    explicit PyIter(std::function<std::optional<T>()> fn)
        : state(std::make_shared<PyIterState<T>>(PyIterState<T>{std::move(fn)})) {}

    std::optional<T> next_opt() const {
        if (!state || !state->next_fn) return std::nullopt;
        return state->next_fn();
    }

    struct Sentinel {};
    struct Cursor {
        PyIter* src;
        std::optional<T> cur;
        bool done;
        Cursor() : src(nullptr), done(true) {}
        explicit Cursor(PyIter* s) : src(s), cur(s->next_opt()), done(!cur.has_value()) {}
        const T& operator*() const { return *cur; }
        Cursor& operator++() {
            cur = src->next_opt();
            done = !cur.has_value();
            return *this;
        }
        bool operator!=(Sentinel) const { return !done; }
    };
    Cursor begin() { return Cursor(this); }
    Sentinel end() const { return Sentinel{}; }
};

template <typename T>
inline PyIter<T> py_iter_from_vec(std::shared_ptr<std::vector<T>> vec) {
    auto idx = std::make_shared<size_t>(0);
    return PyIter<T>([vec, idx]() -> std::optional<T> {
        if (*idx >= vec->size()) return std::nullopt;
        return (*vec)[(*idx)++];
    });
}

// ---- PyNum (dynamic int | float) -------------------------------------------

struct PyNum {
    std::variant<int64_t, double> v;
    PyNum() : v(int64_t(0)) {}
    PyNum(int64_t x) : v(x) {}
    PyNum(double x) : v(x) {}
    PyNum(bool b) : v(int64_t(b ? 1 : 0)) {}
    bool is_int() const { return std::holds_alternative<int64_t>(v); }
    bool is_float() const { return std::holds_alternative<double>(v); }
    int64_t as_int() const {
        if (is_int()) return std::get<int64_t>(v);
        py_trap("a float was used as an int");
    }
    double as_float() const {
        return is_int() ? static_cast<double>(std::get<int64_t>(v)) : std::get<double>(v);
    }
};

// ---- forward decls for hashing/equality/repr -------------------------------

inline int64_t py_int_as_int(int64_t x) { return x; }
inline double py_int_as_float(int64_t x) { return static_cast<double>(x); }
inline PyNum py_int_as_num(int64_t x) { return PyNum(x); }
inline int64_t py_bool_as_int(bool b) { return b ? 1 : 0; }
inline double py_bool_as_float(bool b) { return b ? 1.0 : 0.0; }
inline PyNum py_bool_as_num(bool b) { return PyNum(b); }
inline PyNum py_float_as_num(double x) { return PyNum(x); }
inline int64_t py_num_as_int(const PyNum& x) { return x.as_int(); }
inline double py_num_as_float(const PyNum& x) { return x.as_float(); }

// ---- checked int64 arithmetic ----------------------------------------------

inline int64_t py_int_add(int64_t a, int64_t b) {
    int64_t r = 0;
#if defined(__GNUC__) || defined(__clang__)
    if (__builtin_add_overflow(a, b, &r)) py_trap("integer overflow");
#else
    if ((b > 0 && a > std::numeric_limits<int64_t>::max() - b) ||
        (b < 0 && a < std::numeric_limits<int64_t>::min() - b)) py_trap("integer overflow");
    r = a + b;
#endif
    return r;
}

inline int64_t py_int_sub(int64_t a, int64_t b) {
    int64_t r = 0;
#if defined(__GNUC__) || defined(__clang__)
    if (__builtin_sub_overflow(a, b, &r)) py_trap("integer overflow");
#else
    if ((b < 0 && a > std::numeric_limits<int64_t>::max() + b) ||
        (b > 0 && a < std::numeric_limits<int64_t>::min() + b)) py_trap("integer overflow");
    r = a - b;
#endif
    return r;
}

inline int64_t py_int_mul(int64_t a, int64_t b) {
    int64_t r = 0;
#if defined(__GNUC__) || defined(__clang__)
    if (__builtin_mul_overflow(a, b, &r)) py_trap("integer overflow");
#else
    if (a == 0 || b == 0) return 0;
    if (a == -1 && b == std::numeric_limits<int64_t>::min()) py_trap("integer overflow");
    if (b == -1 && a == std::numeric_limits<int64_t>::min()) py_trap("integer overflow");
    if (a > 0 && b > 0 && a > std::numeric_limits<int64_t>::max() / b) py_trap("integer overflow");
    if (a < 0 && b < 0 && a < std::numeric_limits<int64_t>::max() / b) py_trap("integer overflow");
    if (a > 0 && b < 0 && b < std::numeric_limits<int64_t>::min() / a) py_trap("integer overflow");
    if (a < 0 && b > 0 && a < std::numeric_limits<int64_t>::min() / b) py_trap("integer overflow");
    r = a * b;
#endif
    return r;
}

inline int64_t py_int_neg(int64_t a) {
    if (a == std::numeric_limits<int64_t>::min()) py_trap("integer overflow");
    return -a;
}

inline int64_t py_int_invert(int64_t a) {
    return ~a;
}

inline int64_t py_int_and(int64_t a, int64_t b) { return static_cast<int64_t>(static_cast<uint64_t>(a) & static_cast<uint64_t>(b)); }
inline int64_t py_int_or(int64_t a, int64_t b) { return static_cast<int64_t>(static_cast<uint64_t>(a) | static_cast<uint64_t>(b)); }
inline int64_t py_int_xor(int64_t a, int64_t b) { return static_cast<int64_t>(static_cast<uint64_t>(a) ^ static_cast<uint64_t>(b)); }

inline int64_t py_int_floordiv(int64_t a, int64_t b) {
    if (b == 0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("integer division or modulo by zero"));
    if (a == std::numeric_limits<int64_t>::min() && b == -1) py_trap("integer overflow");
    int64_t q = a / b;
    int64_t r = a % b;
    if (r != 0 && ((a < 0) != (b < 0))) q -= 1;
    return q;
}

inline int64_t py_int_mod(int64_t a, int64_t b) {
    if (b == 0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("integer modulo by zero"));
    if (a == std::numeric_limits<int64_t>::min() && b == -1) return 0;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) r += b;
    return r;
}

inline double py_int_truediv(int64_t a, int64_t b) {
    if (b == 0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("division by zero"));
    constexpr int64_t LIM = (int64_t(1) << 53);
    if (a > LIM || a < -LIM || b > LIM || b < -LIM) py_trap("division of ints beyond 2**53");
    return static_cast<double>(a) / static_cast<double>(b);
}

inline int64_t py_int_pow(int64_t a, int64_t b) {
    if (b < 0) py_trap("a negative exponent makes a float");
    int64_t res = 1;
    int64_t base = a;
    int64_t exp = b;
    while (exp > 0) {
        if (exp & 1) res = py_int_mul(res, base);
        exp >>= 1;
        if (exp > 0) base = py_int_mul(base, base);
    }
    return res;
}

inline int64_t py_int_lshift(int64_t a, int64_t b) {
    if (b < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("negative shift count"));
    if (a == 0 || b == 0) return a;
    if (b >= 63) {
        if (b == 63 && a == -1) return std::numeric_limits<int64_t>::min();
        py_trap("integer overflow");
    }
    uint64_t ua = a < 0 ? (~static_cast<uint64_t>(a) + 1u) : static_cast<uint64_t>(a);
    if (ua > (uint64_t(std::numeric_limits<int64_t>::max()) + (a < 0 ? 1u : 0u)) >> b) {
        py_trap("integer overflow");
    }
    uint64_t shifted = ua << b;
    if (a < 0) {
        if (shifted == (uint64_t(1) << 63)) return std::numeric_limits<int64_t>::min();
        return -static_cast<int64_t>(shifted);
    }
    return static_cast<int64_t>(shifted);
}

inline int64_t py_int_rshift(int64_t a, int64_t b) {
    if (b < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("negative shift count"));
    if (b == 0) return a;
    if (b >= 63) return a < 0 ? -1 : 0;
    if (a >= 0) return static_cast<int64_t>(static_cast<uint64_t>(a) >> b);
    return static_cast<int64_t>(~((~static_cast<uint64_t>(a)) >> b));
}

inline bool py_bool_and(bool a, bool b) { return a && b; }
inline bool py_bool_or(bool a, bool b) { return a || b; }
inline bool py_bool_xor(bool a, bool b) { return a != b; }

// ---- float arithmetic ------------------------------------------------------

inline double py_float_add(double a, double b) { return a + b; }
inline double py_float_sub(double a, double b) { return a - b; }
inline double py_float_mul(double a, double b) { return a * b; }
inline double py_float_neg(double a) { return -a; }

inline double py_float_truediv(double a, double b) {
    if (b == 0.0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("float division by zero"));
    return a / b;
}

inline double py_float_mod(double a, double b) {
    if (b == 0.0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("float modulo by zero"));
    double r = std::fmod(a, b);
    if (r != 0.0) {
        if ((b < 0.0) != (r < 0.0)) r += b;
    } else {
        r = std::copysign(0.0, b);
    }
    return r;
}

inline double py_float_floordiv(double a, double b) {
    if (b == 0.0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("float floor division by zero"));
    double r = std::fmod(a, b);
    double d = (a - r) / b;
    if (r != 0.0 && ((b < 0.0) != (r < 0.0))) d -= 1.0;
    if (d == 0.0) {
        double q = a / b;
        return std::copysign(0.0, q);
    }
    double f = std::floor(d);
    return (d - f > 0.5) ? f + 1.0 : f;
}

inline double py_float_pow(double a, double b) {
    if (a == 0.0 && b < 0.0) throw std::static_pointer_cast<BaseException>(ZeroDivisionError::create("0.0 cannot be raised to a negative power"));
    if (a < 0.0 && std::isfinite(a) && std::isfinite(b) && std::trunc(b) != b) py_trap("a complex result");
    if (a == 1.0) return 1.0;
    if (a == -1.0 && std::isinf(b)) return 1.0;
    double r = std::pow(a, b);
    if (!std::isfinite(r) && std::isfinite(a) && std::isfinite(b)) {
        throw std::static_pointer_cast<BaseException>(OverflowError::create("(34, 'Numerical result out of range')"));
    }
    return r;
}

inline PyNum py_num_add(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return PyNum(py_int_add(std::get<int64_t>(a.v), std::get<int64_t>(b.v)));
    return PyNum(a.as_float() + b.as_float());
}
inline PyNum py_num_sub(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return PyNum(py_int_sub(std::get<int64_t>(a.v), std::get<int64_t>(b.v)));
    return PyNum(a.as_float() - b.as_float());
}
inline PyNum py_num_mul(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return PyNum(py_int_mul(std::get<int64_t>(a.v), std::get<int64_t>(b.v)));
    return PyNum(a.as_float() * b.as_float());
}
inline double py_num_truediv(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return py_int_truediv(std::get<int64_t>(a.v), std::get<int64_t>(b.v));
    return py_float_truediv(a.as_float(), b.as_float());
}
inline PyNum py_num_floordiv(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return PyNum(py_int_floordiv(std::get<int64_t>(a.v), std::get<int64_t>(b.v)));
    return PyNum(py_float_floordiv(a.as_float(), b.as_float()));
}
inline PyNum py_num_mod(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return PyNum(py_int_mod(std::get<int64_t>(a.v), std::get<int64_t>(b.v)));
    return PyNum(py_float_mod(a.as_float(), b.as_float()));
}
inline PyNum py_num_neg(const PyNum& a) {
    if (a.is_int()) return PyNum(py_int_neg(std::get<int64_t>(a.v)));
    return PyNum(-std::get<double>(a.v));
}

inline int64_t py_abs(int64_t a) { return a < 0 ? py_int_neg(a) : a; }
inline double py_abs(double a) { return std::fabs(a); }
inline PyNum py_abs(const PyNum& a) {
    return a.is_int() ? PyNum(py_abs(std::get<int64_t>(a.v))) : PyNum(std::fabs(std::get<double>(a.v)));
}

inline int64_t py_float_to_int(double x) {
    if (std::isnan(x)) throw std::static_pointer_cast<BaseException>(ValueError::create("cannot convert float NaN to integer"));
    if (!std::isfinite(x)) throw std::static_pointer_cast<BaseException>(OverflowError::create("cannot convert float infinity to integer"));
    double t = std::trunc(x);
    if (t < -9223372036854775808.0 || t >= 9223372036854775808.0) py_trap("float out of int64 range");
    return static_cast<int64_t>(t);
}
inline int64_t py_num_to_int(const PyNum& x) {
    return x.is_int() ? std::get<int64_t>(x.v) : py_float_to_int(std::get<double>(x.v));
}
inline int64_t py_bool_to_int(bool b) { return b ? 1 : 0; }
inline int64_t py_int_to_int(int64_t x) { return x; }

inline int64_t py_pow_mod(int64_t a, int64_t b, int64_t m) {
    if (b < 0) py_trap("a modular inverse");
    if (m == 0) throw std::static_pointer_cast<BaseException>(ValueError::create("pow() 3rd argument cannot be 0"));
    if (m == 1 || m == -1) return 0;
    int64_t am = std::abs(m == std::numeric_limits<int64_t>::min() ? py_int_neg(m) : m);
    int64_t x = py_int_mod(a, am);
    int64_t r = 1 % am;
    int64_t exp = b;
    while (exp > 0) {
#if defined(__SIZEOF_INT128__)
        if (exp & 1) r = static_cast<int64_t>((static_cast<__int128>(r) * x) % am);
        x = static_cast<int64_t>((static_cast<__int128>(x) * x) % am);
#else
        if (exp & 1) r = py_int_mod(py_int_mul(r, x), am);
        x = py_int_mod(py_int_mul(x, x), am);
#endif
        exp >>= 1;
    }
    return m < 0 && r != 0 ? r + m : r;
}

// ---- exact BigUint for round() and float formatting ------------------------

struct PyBigUint {
    static constexpr uint32_t BASE = 1000000000u;
    std::vector<uint32_t> d; // little-endian base 1e9

    PyBigUint() = default;
    explicit PyBigUint(uint64_t v) {
        while (v > 0) {
            d.push_back(static_cast<uint32_t>(v % BASE));
            v /= BASE;
        }
    }
    bool is_zero() const { return d.empty(); }
    void trim() { while (!d.empty() && d.back() == 0) d.pop_back(); }

    static int cmp(const PyBigUint& a, const PyBigUint& b) {
        if (a.d.size() != b.d.size()) return a.d.size() < b.d.size() ? -1 : 1;
        for (size_t i = a.d.size(); i-- > 0;) {
            if (a.d[i] != b.d[i]) return a.d[i] < b.d[i] ? -1 : 1;
        }
        return 0;
    }

    void mul_small(uint32_t m) {
        if (m == 0 || is_zero()) { d.clear(); return; }
        uint64_t carry = 0;
        for (auto& limb : d) {
            uint64_t cur = uint64_t(limb) * m + carry;
            limb = static_cast<uint32_t>(cur % BASE);
            carry = cur / BASE;
        }
        while (carry > 0) {
            d.push_back(static_cast<uint32_t>(carry % BASE));
            carry /= BASE;
        }
    }

    void add_small(uint32_t a) {
        uint64_t carry = a;
        for (size_t i = 0; i < d.size() && carry > 0; ++i) {
            uint64_t cur = uint64_t(d[i]) + carry;
            d[i] = static_cast<uint32_t>(cur % BASE);
            carry = cur / BASE;
        }
        while (carry > 0) {
            d.push_back(static_cast<uint32_t>(carry % BASE));
            carry /= BASE;
        }
    }

    void shift_left_bits(int bits) {
        while (bits >= 29) { mul_small(1u << 29); bits -= 29; }
        if (bits > 0) mul_small(1u << bits);
    }

    void mul_pow10(int p) {
        while (p >= 9) { mul_small(BASE); p -= 9; }
        static constexpr uint32_t P10[] = {1, 10, 100, 1000, 10000, 100000, 1000000, 10000000, 100000000};
        if (p > 0) mul_small(P10[p]);
    }

    // Divide this by other; returns quotient and remainder.
    static std::pair<PyBigUint, PyBigUint> divmod(const PyBigUint& a, const PyBigUint& b) {
        if (cmp(a, b) < 0) return {PyBigUint(0), a};
        PyBigUint q, rem;
        q.d.assign(a.d.size(), 0);
        for (size_t i = a.d.size(); i-- > 0;) {
            rem.d.insert(rem.d.begin(), a.d[i]);
            rem.trim();
            if (cmp(rem, b) < 0) { q.d[i] = 0; continue; }
            uint32_t lo = 1, hi = BASE - 1, best = 1;
            while (lo <= hi) {
                uint32_t mid = lo + (hi - lo) / 2;
                PyBigUint prod = b;
                prod.mul_small(mid);
                if (cmp(prod, rem) <= 0) { best = mid; lo = mid + 1; }
                else hi = mid - 1;
            }
            q.d[i] = best;
            PyBigUint prod = b;
            prod.mul_small(best);
            uint64_t borrow = 0;
            for (size_t j = 0; j < rem.d.size(); ++j) {
                int64_t cur = int64_t(rem.d[j]) - (j < prod.d.size() ? int64_t(prod.d[j]) : 0) - int64_t(borrow);
                if (cur < 0) { cur += BASE; borrow = 1; }
                else borrow = 0;
                rem.d[j] = static_cast<uint32_t>(cur);
            }
            rem.trim();
        }
        q.trim();
        rem.trim();
        return {q, rem};
    }

    std::string to_string() const {
        if (is_zero()) return "0";
        std::string s = std::to_string(d.back());
        char buf[16];
        for (size_t i = d.size() - 1; i-- > 0;) {
            std::snprintf(buf, sizeof(buf), "%09u", d[i]);
            s += buf;
        }
        return s;
    }

    bool is_odd() const { return !d.empty() && (d[0] & 1u) != 0; }
};

inline std::pair<PyBigUint, PyBigUint> py_exact_fraction(double x) {
    // x must be finite and >= 0
    uint64_t bits = 0;
    std::memcpy(&bits, &x, sizeof(bits));
    int exp = static_cast<int>((bits >> 52) & 0x7FFu);
    uint64_t mant = bits & ((uint64_t(1) << 52) - 1u);
    if (exp == 0 && mant == 0) return {PyBigUint(0), PyBigUint(1)};
    int shift = 0;
    if (exp == 0) {
        shift = -1074;
    } else {
        mant |= (uint64_t(1) << 52);
        shift = exp - 1023 - 52;
    }
    while (shift < 0 && (mant & 1u) == 0) { mant >>= 1; ++shift; }
    PyBigUint num(mant), den(1);
    if (shift > 0) num.shift_left_bits(shift);
    else if (shift < 0) den.shift_left_bits(-shift);
    return {num, den};
}

inline PyBigUint py_round_div_even(const PyBigUint& num, const PyBigUint& den) {
    auto [q, r] = PyBigUint::divmod(num, den);
    if (!r.is_zero()) {
        r.mul_small(2);
        int c = PyBigUint::cmp(r, den);
        if (c > 0 || (c == 0 && q.is_odd())) q.add_small(1);
    }
    return q;
}

inline std::string py_fixed(double x, int digits) {
    bool neg = std::signbit(x);
    double ax = std::fabs(x);
    if (ax >= 1e300 && digits > 0) {
        return py_fixed(x, 0) + "." + std::string(static_cast<size_t>(digits), '0');
    }
    auto [n, d] = py_exact_fraction(ax);
    if (digits > 0) n.mul_pow10(digits);
    PyBigUint q = py_round_div_even(n, d);
    std::string text = q.to_string();
    if (static_cast<int>(text.size()) < digits + 1) {
        text.insert(0, static_cast<size_t>(digits + 1) - text.size(), '0');
    }
    std::string out = neg ? "-" : "";
    if (digits > 0) {
        size_t cut = text.size() - static_cast<size_t>(digits);
        out += text.substr(0, cut) + "." + text.substr(cut);
    } else {
        out += text;
    }
    return out;
}

inline int64_t py_round_int(double x) {
    py_float_to_int(x); // NaN / Inf / range check
    bool neg = std::signbit(x);
    double ax = std::fabs(x);
    auto [n, d] = py_exact_fraction(ax);
    PyBigUint q = py_round_div_even(n, d);
    std::string s = q.to_string();
    if (neg) s = "-" + s;
    int64_t out = 0;
    auto [ptr, ec] = std::from_chars(s.data(), s.data() + s.size(), out);
    if (ec != std::errc() || ptr != s.data() + s.size()) py_trap("rounded float out of int64 range");
    return out;
}

inline double py_round_to(double x, int64_t digits) {
    if (!std::isfinite(x) || digits > 323) return x;
    bool neg = std::signbit(x);
    if (digits < -323) return neg ? -0.0 : 0.0;
    if (digits < 0) {
        double ax = std::fabs(x);
        auto [n, d] = py_exact_fraction(ax);
        PyBigUint whole = d;
        whole.mul_pow10(static_cast<int>(-digits));
        PyBigUint q = py_round_div_even(n, whole);
        q.mul_pow10(static_cast<int>(-digits));
        std::string s = (neg ? "-" : "") + q.to_string();
        return std::strtod(s.c_str(), nullptr);
    }
    std::string s = py_fixed(x, static_cast<int>(digits));
    double r = std::strtod(s.c_str(), nullptr);
    return (r == 0.0 && neg) ? -0.0 : r;
}

inline int64_t py_round_int(int64_t x) { return x; }
inline int64_t py_round_to(int64_t x, int64_t digits) {
    if (digits >= 0) return x;
    int64_t d = -digits;
    if (d >= 19) return 0;
    int64_t p = 1;
    for (int64_t i = 0; i < d; ++i) p *= 10;
    bool neg = x < 0;
    uint64_t ax = neg ? (~static_cast<uint64_t>(x) + 1u) : static_cast<uint64_t>(x);
    uint64_t up = static_cast<uint64_t>(p);
    uint64_t q = ax / up;
    uint64_t r = ax % up;
    uint64_t twice = r * 2u;
    if (twice > up || (twice == up && (q & 1u))) ++q;
    uint64_t mag = q * up;
    if (neg) {
        if (mag == (uint64_t(1) << 63)) return std::numeric_limits<int64_t>::min();
        return -static_cast<int64_t>(mag);
    }
    if (mag > static_cast<uint64_t>(std::numeric_limits<int64_t>::max())) py_trap("integer overflow");
    return static_cast<int64_t>(mag);
}

// ---- float repr & scientific/general ---------------------------------------

inline std::string py_float_repr(double x) {
    if (std::isnan(x)) return "nan";
    if (!std::isfinite(x)) return x > 0.0 ? "inf" : "-inf";
    if (x == 0.0) return std::signbit(x) ? "-0.0" : "0.0";
    bool neg = std::signbit(x);
    double ax = std::fabs(x);
    char buf[64];
    auto [ptr, ec] = std::to_chars(buf, buf + sizeof(buf), ax, std::chars_format::scientific);
    if (ec != std::errc()) {
        std::snprintf(buf, sizeof(buf), "%.17g", ax);
        ptr = buf + std::strlen(buf);
    }
    std::string sci(buf, static_cast<size_t>(ptr - buf));
    size_t epos = sci.find('e');
    std::string mant = epos == std::string::npos ? sci : sci.substr(0, epos);
    int power = epos == std::string::npos ? 0 : std::stoi(sci.substr(epos + 1));
    if (power < -4 || power >= 16) {
        std::string exp_str = std::to_string(std::abs(power));
        if (exp_str.size() < 2) exp_str.insert(0, "0");
        return (neg ? "-" : "") + mant + "e" + (power < 0 ? "-" : "+") + exp_str;
    }
    std::string digits;
    for (char c : mant) if (c != '.') digits.push_back(c);
    std::string text;
    if (power < 0) {
        text = "0." + std::string(static_cast<size_t>(-power - 1), '0') + digits;
    } else if (static_cast<int>(digits.size()) <= power + 1) {
        text = digits + std::string(static_cast<size_t>(power + 1) - digits.size(), '0') + ".0";
    } else {
        text = digits.substr(0, static_cast<size_t>(power + 1)) + "." + digits.substr(static_cast<size_t>(power + 1));
    }
    return (neg ? "-" : "") + text;
}

inline std::string py_scientific(double x, int digits) {
    bool neg = std::signbit(x);
    double ax = std::fabs(x);
    if (ax == 0.0) {
        return std::string(neg ? "-0" : "0") + (digits > 0 ? "." + std::string(static_cast<size_t>(digits), '0') : "") + "e+00";
    }
    auto [n, d] = py_exact_fraction(ax);
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%.1e", ax);
    const char* ep = std::strchr(buf, 'e');
    int power = ep ? std::atoi(ep + 1) : 0;
    auto at = [&](int e) -> std::string {
        int up = digits - e;
        PyBigUint a = n, b = d;
        if (up > 0) a.mul_pow10(up);
        else if (up < 0) b.mul_pow10(-up);
        return py_round_div_even(a, b).to_string();
    };
    std::string text = at(power);
    if (static_cast<int>(text.size()) > digits + 1) {
        ++power;
        text = at(power);
    }
    while (static_cast<int>(text.size()) < digits + 1) {
        --power;
        text = at(power);
    }
    std::string exp_str = std::to_string(std::abs(power));
    if (exp_str.size() < 2) exp_str.insert(0, "0");
    return (neg ? "-" : "") + text.substr(0, 1) + (digits > 0 ? "." + text.substr(1) : "") + "e" + (power < 0 ? "-" : "+") + exp_str;
}

inline std::string py_general(double x, int precision, bool sharp) {
    int p = precision == 0 ? 1 : precision;
    if (x == 0.0) return std::signbit(x) ? "-0" : "0";
    std::string sci = py_scientific(x, p - 1);
    size_t epos = sci.find('e');
    std::string m = sci.substr(0, epos);
    int power = std::stoi(sci.substr(epos + 1));
    auto trim = [&](std::string t) -> std::string {
        if (!sharp && t.find('.') != std::string::npos) {
            while (!t.empty() && t.back() == '0') t.pop_back();
            if (!t.empty() && t.back() == '.') t.pop_back();
        }
        return t;
    };
    if (power < -4 || power >= p) {
        std::string exp_str = std::to_string(std::abs(power));
        if (exp_str.size() < 2) exp_str.insert(0, "0");
        return trim(m) + "e" + (power < 0 ? "-" : "+") + exp_str;
    }
    return trim(py_fixed(x, std::max(0, p - 1 - power)));
}

// ---- UTF-8 helpers ---------------------------------------------------------

inline std::vector<char32_t> py_utf8_decode(const std::string& s) {
    std::vector<char32_t> out;
    out.reserve(s.size());
    size_t i = 0, n = s.size();
    while (i < n) {
        uint8_t c = static_cast<uint8_t>(s[i]);
        char32_t cp = 0;
        if (c < 0x80) { cp = c; i += 1; }
        else if ((c & 0xE0) == 0xC0 && i + 1 < n) {
            cp = ((c & 0x1F) << 6) | (static_cast<uint8_t>(s[i + 1]) & 0x3F);
            i += 2;
        } else if ((c & 0xF0) == 0xE0 && i + 2 < n) {
            cp = ((c & 0x0F) << 12) | ((static_cast<uint8_t>(s[i + 1]) & 0x3F) << 6) | (static_cast<uint8_t>(s[i + 2]) & 0x3F);
            i += 3;
        } else if ((c & 0xF8) == 0xF0 && i + 3 < n) {
            cp = ((c & 0x07) << 18) | ((static_cast<uint8_t>(s[i + 1]) & 0x3F) << 12) |
                 ((static_cast<uint8_t>(s[i + 2]) & 0x3F) << 6) | (static_cast<uint8_t>(s[i + 3]) & 0x3F);
            i += 4;
        } else {
            py_trap("invalid UTF-8 string");
        }
        out.push_back(cp);
    }
    return out;
}

inline void py_utf8_push(std::string& out, char32_t cp) {
    if (cp < 0x80) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

inline std::string py_utf8_encode(const std::vector<char32_t>& cps, size_t start = 0, size_t end = std::string::npos) {
    if (end == std::string::npos || end > cps.size()) end = cps.size();
    std::string out;
    for (size_t i = start; i < end; ++i) py_utf8_push(out, cps[i]);
    return out;
}

inline bool py_is_ascii(const std::string& s) {
    for (unsigned char c : s) if (c >= 0x80) return false;
    return true;
}

inline size_t py_utf8_len(const std::string& s) {
    if (py_is_ascii(s)) return s.size();
    size_t count = 0;
    for (unsigned char c : s) if ((c & 0xC0) != 0x80) ++count;
    return count;
}

inline bool py_is_space_cp(char32_t c) {
    if (c == ' ' || (c >= '\t' && c <= '\r') || (c >= 0x1C && c <= 0x20)) return true;
    if (c == 0x85 || c == 0xA0 || c == 0x1680) return true;
    if (c >= 0x2000 && c <= 0x200A) return true;
    return c == 0x2028 || c == 0x2029 || c == 0x202F || c == 0x205F || c == 0x3000;
}

inline int64_t py_ord(const std::string& s) {
    auto cps = py_utf8_decode(s);
    if (cps.size() != 1) {
        throw std::static_pointer_cast<BaseException>(
            TypeError::create("ord() expected a character, but string of length " + std::to_string(cps.size()) + " found"));
    }
    return static_cast<int64_t>(cps[0]);
}

inline std::string py_chr(int64_t n) {
    if (n < 0 || n > 0x10FFFF) throw std::static_pointer_cast<BaseException>(ValueError::create("chr() arg not in range(0x110000)"));
    if (n >= 0xD800 && n < 0xE000) py_trap("a lone surrogate");
    std::string out;
    py_utf8_push(out, static_cast<char32_t>(n));
    return out;
}

// ---- repr & str ------------------------------------------------------------

// Whether repr() shows a character as it is. Characters outside both tables stop the program: their class depends on the Unicode version.
inline bool py_shown(char32_t n) {
    static const char32_t shown[][2] = {{0xA1, 0xAC}, {0xAE, 0x377}, {0x37A, 0x37F}, {0x384, 0x38A}, {0x38E, 0x3A1}, {0x3A3, 0x52F}, {0x5D0, 0x5EA}, {0x620, 0x6DC}, {0x904, 0x939}, {0x1E00, 0x1F15}, {0x2010, 0x2027}, {0x2030, 0x205E}, {0x20A0, 0x20BF}, {0x2100, 0x218B}, {0x2190, 0x2426}, {0x2460, 0x2B73}, {0x3001, 0x303F}, {0x3041, 0x3096}, {0x3099, 0x30FF}, {0x4E00, 0x9FFC}, {0xAC00, 0xD7A3}, {0xFF01, 0xFFBE}, {0x1D400, 0x1D454}, {0x1F300, 0x1F6D7}, {0x1F900, 0x1F978}, {0x1F980, 0x1F9CB}, {0x20000, 0x2A6DD}};
    static const char32_t escaped[][2] = {{0x80, 0xA0}, {0xAD, 0xAD}, {0x2000, 0x200F}, {0x2028, 0x202F}, {0x205F, 0x206F}, {0x3000, 0x3000}, {0xE000, 0xF8FF}, {0xFEFF, 0xFEFF}};
    for (auto& r : shown) if (r[0] <= n && n <= r[1]) return true;
    for (auto& r : escaped) if (r[0] <= n && n <= r[1]) return false;
    py_trap("the repr of this character");
}
inline std::string py_text_repr(const std::string& s) {
    bool has_single = s.find('\'') != std::string::npos;
    bool has_double = s.find('"') != std::string::npos;
    char quote = (has_single && !has_double) ? '"' : '\'';
    std::string out;
    out.push_back(quote);
    auto cps = py_utf8_decode(s);
    char hexbuf[16];
    for (char32_t cp : cps) {
        if (cp == static_cast<char32_t>(quote) || cp == '\\') { out.push_back('\\'); out.push_back(static_cast<char>(cp)); }
        else if (cp == '\n') out += "\\n";
        else if (cp == '\r') out += "\\r";
        else if (cp == '\t') out += "\\t";
        else if (cp < 32 || cp == 127) {
            std::snprintf(hexbuf, sizeof(hexbuf), "\\x%02x", static_cast<unsigned>(cp));
            out += hexbuf;
        } else if (cp < 127) {
            out.push_back(static_cast<char>(cp));
        } else if (!py_shown(cp)) {
            if (cp < 256) std::snprintf(hexbuf, sizeof(hexbuf), "\\x%02x", static_cast<unsigned>(cp));
            else if (cp < 65536) std::snprintf(hexbuf, sizeof(hexbuf), "\\u%04x", static_cast<unsigned>(cp));
            else std::snprintf(hexbuf, sizeof(hexbuf), "\\U%08x", static_cast<unsigned>(cp));
            out += hexbuf;
        } else {
            py_utf8_push(out, cp);
        }
    }
    out.push_back(quote);
    return out;
}

inline std::string py_bytes_repr(const PyBytes& b) {
    bool has_single = false, has_double = false;
    for (uint8_t n : b.items) { if (n == '\'') has_single = true; if (n == '"') has_double = true; }
    char quote = (has_single && !has_double) ? '"' : '\'';
    std::string out = "b";
    out.push_back(quote);
    char hexbuf[8];
    for (uint8_t n : b.items) {
        if (n == static_cast<uint8_t>(quote) || n == '\\') { out.push_back('\\'); out.push_back(static_cast<char>(n)); }
        else if (n == '\n') out += "\\n";
        else if (n == '\r') out += "\\r";
        else if (n == '\t') out += "\\t";
        else if (n < 32 || n > 126) { std::snprintf(hexbuf, sizeof(hexbuf), "\\x%02x", unsigned(n)); out += hexbuf; }
        else out.push_back(static_cast<char>(n));
    }
    out.push_back(quote);
    return out;
}

// Forward declarations for container repr/eq/hash
template <typename K, typename V> struct PyDictObj;
template <typename K, typename V> using PyDict = std::shared_ptr<PyDictObj<K, V>>;
template <typename K> struct PySetObj;
template <typename K> using PySet = std::shared_ptr<PySetObj<K>>;

inline std::string py_repr(std::nullptr_t) { return "None"; }
inline std::string py_repr(bool b) { return b ? "True" : "False"; }
inline std::string py_repr(int64_t x) { return std::to_string(x); }
inline std::string py_repr(double x) { return py_float_repr(x); }
inline std::string py_repr(const PyNum& x) { return x.is_int() ? std::to_string(std::get<int64_t>(x.v)) : py_float_repr(std::get<double>(x.v)); }
inline std::string py_repr(const std::string& s) { return py_text_repr(s); }
inline std::string py_repr(const char* s) { return py_text_repr(std::string(s)); }
inline std::string py_repr(const PyBytes& b) { return py_bytes_repr(b); }

template <typename T>
std::string py_repr(const std::optional<T>& o);
template <typename T>
std::string py_repr(const std::shared_ptr<T>& p);
template <typename T>
std::string py_repr(const PyList<T>& xs);
template <typename T>
std::string py_repr(const PyDeque<T>& d);
template <typename T>
std::string py_repr(const PyVTuple<T>& t);
template <typename... Ts>
std::string py_repr(const std::tuple<Ts...>& t);
template <typename K, typename V>
std::string py_repr(const PyDict<K, V>& d);
template <typename K>
std::string py_repr(const PySet<K>& s);

inline std::string py_str(std::nullptr_t) { return "None"; }
inline std::string py_str(bool b) { return b ? "True" : "False"; }
inline std::string py_str(int64_t x) { return std::to_string(x); }
inline std::string py_str(double x) { return py_float_repr(x); }
inline std::string py_str(const PyNum& x) { return py_repr(x); }
inline std::string py_str(const std::string& s) { return s; }
inline std::string py_str(const char* s) { return std::string(s); }
inline std::string py_str(const PyBytes& b) { return py_bytes_repr(b); }

template <typename T>
inline std::string py_str(const std::optional<T>& o) { return o.has_value() ? py_str(*o) : "None"; }
template <typename T>
inline std::string py_str(const std::shared_ptr<T>& p) {
    if (!p) return "None";
    if constexpr (std::is_base_of_v<PyObject, T>) return p->str_();
    else return py_repr(p);
}
template <typename T>
inline std::string py_str(const PyList<T>& xs) { return py_repr(xs); }
template <typename T>
inline std::string py_str(const PyDeque<T>& d) { return py_repr(d); }
template <typename T>
inline std::string py_str(const PyVTuple<T>& t) { return py_repr(t); }
template <typename... Ts>
inline std::string py_str(const std::tuple<Ts...>& t) { return py_repr(t); }
template <typename K, typename V>
inline std::string py_str(const PyDict<K, V>& d) { return py_repr(d); }
template <typename K>
inline std::string py_str(const PySet<K>& s) { return py_repr(s); }

// ---- equality, ordering, hashing -------------------------------------------

inline int py_cmp_int_double(int64_t i, double d) {
    if (std::isnan(d)) return -2; // unordered
    if (std::isinf(d)) return d > 0 ? -1 : 1;
    if (d < -9223372036854775808.0) return 1;
    if (d >= 9223372036854775808.0) return -1;
    double t = std::trunc(d);
    int64_t di = static_cast<int64_t>(t);
    if (i != di) return i < di ? -1 : 1;
    if (d == t) return 0;
    return d > t ? -1 : 1;
}

inline bool py_eq(std::nullptr_t, std::nullptr_t) { return true; }
inline bool py_eq(bool a, bool b) { return a == b; }
inline bool py_eq(int64_t a, int64_t b) { return a == b; }
inline bool py_eq(double a, double b) { return a == b; }
inline bool py_eq(int64_t a, bool b) { return a == (b ? 1 : 0); }
inline bool py_eq(bool a, int64_t b) { return (a ? 1 : 0) == b; }
inline bool py_eq(double a, bool b) { return a == (b ? 1.0 : 0.0); }
inline bool py_eq(bool a, double b) { return (a ? 1.0 : 0.0) == b; }
inline bool py_eq(int64_t a, double b) { return py_cmp_int_double(a, b) == 0; }
inline bool py_eq(double a, int64_t b) { return py_cmp_int_double(b, a) == 0; }
inline bool py_eq(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return std::get<int64_t>(a.v) == std::get<int64_t>(b.v);
    if (a.is_float() && b.is_float()) return std::get<double>(a.v) == std::get<double>(b.v);
    if (a.is_int()) return py_eq(std::get<int64_t>(a.v), std::get<double>(b.v));
    return py_eq(std::get<double>(a.v), std::get<int64_t>(b.v));
}
inline bool py_eq(const PyNum& a, int64_t b) { return py_eq(a, PyNum(b)); }
inline bool py_eq(int64_t a, const PyNum& b) { return py_eq(PyNum(a), b); }
inline bool py_eq(const PyNum& a, double b) { return py_eq(a, PyNum(b)); }
inline bool py_eq(double a, const PyNum& b) { return py_eq(PyNum(a), b); }
inline bool py_eq(const PyNum& a, bool b) { return py_eq(a, PyNum(b)); }
inline bool py_eq(bool a, const PyNum& b) { return py_eq(PyNum(a), b); }
inline bool py_eq(const std::string& a, const std::string& b) { return a == b; }
inline bool py_eq(const PyBytes& a, const PyBytes& b) { return a.items == b.items; }

template <typename A>
inline bool py_eq(const std::optional<A>& a, std::nullptr_t) { return !a.has_value(); }
template <typename A>
inline bool py_eq(std::nullptr_t, const std::optional<A>& a) { return !a.has_value(); }
template <typename A>
inline bool py_eq(const std::shared_ptr<A>& a, std::nullptr_t) { return !a; }
template <typename A>
inline bool py_eq(std::nullptr_t, const std::shared_ptr<A>& a) { return !a; }

template <typename A, typename B>
bool py_eq(const std::optional<A>& a, const std::optional<B>& b);
template <typename A, typename B>
bool py_eq(const std::optional<A>& a, const B& b);
template <typename A, typename B>
bool py_eq(const A& a, const std::optional<B>& b);
template <typename A, typename B>
bool py_eq(const PyList<A>& a, const PyList<B>& b);
template <typename T>
inline bool py_eq(const PyList<T>& a, std::nullptr_t) { return !a; }
template <typename T>
inline bool py_eq(std::nullptr_t, const PyList<T>& a) { return !a; }
template <typename A, typename B>
bool py_eq(const PyDeque<A>& a, const PyDeque<B>& b);
template <typename A, typename B>
bool py_eq(const PyVTuple<A>& a, const PyVTuple<B>& b);
template <typename... As, typename... Bs>
bool py_eq(const std::tuple<As...>& a, const std::tuple<Bs...>& b);
template <typename K, typename V>
bool py_eq(const PyDict<K, V>& a, const PyDict<K, V>& b);
template <typename K>
bool py_eq(const PySet<K>& a, const PySet<K>& b);
template <typename A, typename B>
inline bool py_eq(const std::shared_ptr<A>& a, const std::shared_ptr<B>& b) {
    if (static_cast<const void*>(a.get()) == static_cast<const void*>(b.get())) return true;
    if (!a || !b) return false;
    if constexpr (std::is_base_of_v<PyObject, A> && std::is_base_of_v<PyObject, B>) {
        if (a->has_eq_()) return a->eq_obj_(std::static_pointer_cast<PyObject>(b));
        return false;
    } else {
        return false;
    }
}

template <typename A, typename B>
inline bool py_item_eq(const A& a, const B& b) {
    if constexpr (std::is_same_v<A, double> && std::is_same_v<B, double>) {
        if (std::isnan(a) && std::isnan(b)) return true;
        return a == b;
    } else if constexpr (std::is_same_v<A, PyNum> && std::is_same_v<B, PyNum>) {
        if (a.is_float() && b.is_float() && std::isnan(std::get<double>(a.v)) && std::isnan(std::get<double>(b.v))) return true;
        return py_eq(a, b);
    } else {
        return py_eq(a, b);
    }
}

template <typename A, typename B>
inline bool py_eq(const std::optional<A>& a, const std::optional<B>& b) {
    if (!a.has_value() && !b.has_value()) return true;
    if (!a.has_value() || !b.has_value()) return false;
    return py_eq(*a, *b);
}
template <typename A, typename B>
inline bool py_eq(const std::optional<A>& a, const B& b) { return a.has_value() && py_eq(*a, b); }
template <typename A, typename B>
inline bool py_eq(const A& a, const std::optional<B>& b) { return b.has_value() && py_eq(a, *b); }

template <typename A, typename B>
inline bool py_same(const std::shared_ptr<A>& a, const std::shared_ptr<B>& b) {
    return static_cast<const void*>(a.get()) == static_cast<const void*>(b.get());
}
template <typename A>
inline bool py_same(const std::shared_ptr<A>& a, std::nullptr_t) { return !a; }
template <typename A>
inline bool py_same(std::nullptr_t, const std::shared_ptr<A>& a) { return !a; }
template <typename A>
inline bool py_same(const std::optional<A>& a, std::nullptr_t) { return !a.has_value(); }
template <typename A>
inline bool py_same(std::nullptr_t, const std::optional<A>& a) { return !a.has_value(); }
inline bool py_same(std::nullptr_t, std::nullptr_t) { return true; }
inline bool py_same(bool a, bool b) { return a == b; }
inline bool py_same(int64_t a, int64_t b) { return a == b; }
inline bool py_same(double a, double b) {
    uint64_t x, y;
    std::memcpy(&x, &a, sizeof(x));
    std::memcpy(&y, &b, sizeof(y));
    return x == y;
}
inline bool py_same(const std::string& a, const std::string& b) { return a == b; }
inline bool py_same(const PyBytes& a, const PyBytes& b) { return a.items == b.items; }
template <typename A>
inline bool py_same(const PyVTuple<A>& a, const PyVTuple<A>& b) { return a.items.get() == b.items.get(); }

inline bool py_lt(bool a, bool b) { return !a && b; }
inline bool py_lt(int64_t a, int64_t b) { return a < b; }
inline bool py_lt(double a, double b) { return a < b; }
inline bool py_lt(int64_t a, bool b) { return a < (b ? 1 : 0); }
inline bool py_lt(bool a, int64_t b) { return (a ? 1 : 0) < b; }
inline bool py_lt(double a, bool b) { return a < (b ? 1.0 : 0.0); }
inline bool py_lt(bool a, double b) { return (a ? 1.0 : 0.0) < b; }
inline bool py_lt(int64_t a, double b) { return py_cmp_int_double(a, b) == -1; }
inline bool py_lt(double a, int64_t b) { return py_cmp_int_double(b, a) == 1; }
inline bool py_lt(const PyNum& a, const PyNum& b) {
    if (a.is_int() && b.is_int()) return std::get<int64_t>(a.v) < std::get<int64_t>(b.v);
    if (a.is_float() && b.is_float()) return std::get<double>(a.v) < std::get<double>(b.v);
    if (a.is_int()) return py_lt(std::get<int64_t>(a.v), std::get<double>(b.v));
    return py_lt(std::get<double>(a.v), std::get<int64_t>(b.v));
}
inline bool py_lt(const PyNum& a, int64_t b) { return py_lt(a, PyNum(b)); }
inline bool py_lt(int64_t a, const PyNum& b) { return py_lt(PyNum(a), b); }
inline bool py_lt(const PyNum& a, double b) { return py_lt(a, PyNum(b)); }
inline bool py_lt(double a, const PyNum& b) { return py_lt(PyNum(a), b); }
inline bool py_lt(const std::string& a, const std::string& b) {
    if (py_is_ascii(a) && py_is_ascii(b)) return a < b;
    auto p = py_utf8_decode(a), q = py_utf8_decode(b);
    return p < q;
}
inline bool py_lt(const PyBytes& a, const PyBytes& b) { return a.items < b.items; }

template <typename A, typename B>
inline bool py_lt(const std::shared_ptr<A>& a, const std::shared_ptr<B>& b) {
    if (!a || !b) py_trap("ordering None");
    if constexpr (std::is_base_of_v<PyObject, A> && std::is_base_of_v<PyObject, B>) {
        return a->lt_obj_(std::static_pointer_cast<PyObject>(b));
    } else {
        py_trap("ordering objects without __lt__");
    }
}

template <typename A, typename B>
bool py_lt(const PyList<A>& a, const PyList<B>& b);
template <typename A, typename B>
bool py_lt(const PyVTuple<A>& a, const PyVTuple<B>& b);
template <typename... As, typename... Bs>
bool py_lt(const std::tuple<As...>& a, const std::tuple<Bs...>& b);

template <typename A, typename B>
inline bool py_gt(const A& a, const B& b) { return py_lt(b, a); }
template <typename A, typename B>
inline bool py_le(const A& a, const B& b) { return py_lt(a, b) || py_eq(a, b); }
template <typename A, typename B>
inline bool py_ge(const A& a, const B& b) { return py_lt(b, a) || py_eq(a, b); }

template <typename A, typename B>
inline int64_t py_order(const A& a, const B& b) {
    if (py_lt(a, b)) return -1;
    if (py_lt(b, a)) return 1;
    return 0;
}

// Tuple helpers
template <typename... Ts, size_t... Is>
inline std::string py_tuple_repr_impl(const std::tuple<Ts...>& t, std::index_sequence<Is...>) {
    std::string out = "(";
    size_t idx = 0;
    ((out += (idx++ ? ", " : "") + py_repr(std::get<Is>(t))), ...);
    if (sizeof...(Ts) == 1) out += ",";
    out += ")";
    return out;
}
template <typename... Ts>
inline std::string py_repr(const std::tuple<Ts...>& t) {
    return py_tuple_repr_impl(t, std::index_sequence_for<Ts...>{});
}

template <typename... As, typename... Bs, size_t... Is>
inline bool py_tuple_eq_impl(const std::tuple<As...>& a, const std::tuple<Bs...>& b, std::index_sequence<Is...>) {
    return (py_item_eq(std::get<Is>(a), std::get<Is>(b)) && ...);
}
template <typename... As, typename... Bs>
inline bool py_eq(const std::tuple<As...>& a, const std::tuple<Bs...>& b) {
    if constexpr (sizeof...(As) != sizeof...(Bs)) return false;
    else return py_tuple_eq_impl(a, b, std::index_sequence_for<As...>{});
}

template <typename... As, typename... Bs>
inline bool py_tuple_lt_impl(const std::tuple<As...>&, const std::tuple<Bs...>&, std::integral_constant<size_t, sizeof...(As)>) {
    return sizeof...(As) < sizeof...(Bs);
}
template <size_t I = 0, typename... As, typename... Bs>
inline bool py_tuple_lt_step(const std::tuple<As...>& a, const std::tuple<Bs...>& b) {
    if constexpr (I == sizeof...(As) || I == sizeof...(Bs)) {
        return sizeof...(As) < sizeof...(Bs);
    } else {
        if (!py_eq(std::get<I>(a), std::get<I>(b))) return py_lt(std::get<I>(a), std::get<I>(b));
        return py_tuple_lt_step<I + 1>(a, b);
    }
}
template <typename... As, typename... Bs>
inline bool py_lt(const std::tuple<As...>& a, const std::tuple<Bs...>& b) {
    return py_tuple_lt_step<0>(a, b);
}

// Sequence eq/lt/repr
template <typename A, typename B>
inline bool py_eq(const PyList<A>& a, const PyList<B>& b) {
    if (a.get() == b.get()) return true;
    if (!a || !b || a->size() != b->size()) return false;
    for (size_t i = 0; i < a->size(); ++i) if (!py_item_eq((*a)[i], (*b)[i])) return false;
    return true;
}
template <typename A, typename B>
inline bool py_eq(const PyDeque<A>& a, const PyDeque<B>& b) {
    if (a.get() == b.get()) return true;
    if (!a || !b || a->size() != b->size()) return false;
    for (size_t i = 0; i < a->size(); ++i) if (!py_item_eq((*a)[i], (*b)[i])) return false;
    return true;
}
template <typename A, typename B>
inline bool py_eq(const PyVTuple<A>& a, const PyVTuple<B>& b) {
    if (a.size() != b.size()) return false;
    for (size_t i = 0; i < a.size(); ++i) if (!py_item_eq(a[i], b[i])) return false;
    return true;
}
template <typename A, typename B>
inline bool py_lt(const PyList<A>& a, const PyList<B>& b) {
    size_t n = std::min(a->size(), b->size());
    for (size_t i = 0; i < n; ++i) if (!py_eq((*a)[i], (*b)[i])) return py_lt((*a)[i], (*b)[i]);
    return a->size() < b->size();
}
template <typename A, typename B>
inline bool py_lt(const PyVTuple<A>& a, const PyVTuple<B>& b) {
    size_t n = std::min(a.size(), b.size());
    for (size_t i = 0; i < n; ++i) if (!py_eq(a[i], b[i])) return py_lt(a[i], b[i]);
    return a.size() < b.size();
}

template <typename T>
inline std::string py_repr(const std::optional<T>& o) { return o.has_value() ? py_repr(*o) : "None"; }
template <typename T>
inline std::string py_repr(const std::shared_ptr<T>& p) {
    if (!p) return "None";
    if constexpr (std::is_base_of_v<PyObject, T>) return p->repr_();
    else py_trap("the address of an object");
}
template <typename T>
inline std::string py_repr(const PyList<T>& xs) {
    if (!xs) return "None";
    std::string out = "[";
    for (size_t i = 0; i < xs->size(); ++i) { if (i) out += ", "; out += py_repr((*xs)[i]); }
    out += "]";
    return out;
}
template <typename T>
inline std::string py_repr(const PyDeque<T>& d) {
    if (!d) return "None";
    std::string out = "deque([";
    for (size_t i = 0; i < d->size(); ++i) { if (i) out += ", "; out += py_repr((*d)[i]); }
    out += "])";
    return out;
}
template <typename T>
inline std::string py_repr(const PyVTuple<T>& t) {
    std::string out = "(";
    for (size_t i = 0; i < t.size(); ++i) { if (i) out += ", "; out += py_repr(t[i]); }
    if (t.size() == 1) out += ",";
    out += ")";
    return out;
}

// Hashing
inline int64_t py_hash_finish(uint64_t h) {
    int64_t s = static_cast<int64_t>(h);
    return s == -1 ? -2 : s;
}
inline int64_t py_hash(std::nullptr_t) { return 0; }
inline int64_t py_hash(bool b) { return b ? 1 : 0; }
inline int64_t py_hash(int64_t x) { return x == -1 ? -2 : x; }
inline int64_t py_hash(double x) {
    if (std::isnan(x)) return 0;
    if (std::isfinite(x) && x >= -9223372036854775808.0 && x < 9223372036854775808.0 && std::trunc(x) == x) {
        return py_hash(static_cast<int64_t>(x));
    }
    double z = x == 0.0 ? 0.0 : x;
    uint64_t bits = 0;
    std::memcpy(&bits, &z, sizeof(bits));
    return py_hash_finish(bits);
}
inline int64_t py_hash(const PyNum& x) {
    return x.is_int() ? py_hash(std::get<int64_t>(x.v)) : py_hash(std::get<double>(x.v));
}
inline int64_t py_hash(const std::string& s) {
    uint64_t h = 14695981039346656037ULL;
    for (unsigned char c : s) h = (h ^ c) * 1099511628211ULL;
    return py_hash_finish(h);
}
inline int64_t py_hash(const PyBytes& b) {
    uint64_t h = 14695981039346656037ULL;
    for (uint8_t c : b.items) h = (h ^ c) * 1099511628211ULL;
    return py_hash_finish(h);
}
template <typename T>
inline int64_t py_hash(const std::optional<T>& o) { return o.has_value() ? py_hash(*o) : 0; }
template <typename T>
inline int64_t py_hash(const std::shared_ptr<T>& p) {
    if (!p) return 0;
    if constexpr (std::is_base_of_v<PyObject, T>) return p->hash_();
    else return static_cast<int64_t>(reinterpret_cast<uintptr_t>(p.get()));
}
template <typename T>
inline int64_t py_hash(const PyVTuple<T>& t) {
    uint64_t h = 0x345678ULL;
    for (size_t i = 0; i < t.size(); ++i) h = (h ^ static_cast<uint64_t>(py_hash(t[i]))) * 1000003ULL;
    return py_hash_finish(h ^ t.size());
}
template <typename... Ts, size_t... Is>
inline int64_t py_tuple_hash_impl(const std::tuple<Ts...>& t, std::index_sequence<Is...>) {
    uint64_t h = 0x345678ULL;
    ((h = (h ^ static_cast<uint64_t>(py_hash(std::get<Is>(t)))) * 1000003ULL), ...);
    return py_hash_finish(h ^ sizeof...(Ts));
}
template <typename... Ts>
inline int64_t py_hash(const std::tuple<Ts...>& t) {
    return py_tuple_hash_impl(t, std::index_sequence_for<Ts...>{});
}

// ---- PyDict / PyCounter / defaultdict --------------------------------------

template <typename K, typename V>
struct PyDictObj {
    struct Entry {
        K key;
        V val;
        bool alive = true;
    };
    std::vector<Entry> entries;
    std::unordered_map<int64_t, std::vector<size_t>> buckets;
    size_t count = 0;
    std::function<V()> factory;
    bool counter = false;

    size_t size() const { return count; }

    std::optional<size_t> find_idx(const K& key) const {
        int64_t h = py_hash(key);
        auto it = buckets.find(h);
        if (it == buckets.end()) return std::nullopt;
        for (size_t idx : it->second) {
            if (entries[idx].alive && py_item_eq(entries[idx].key, key)) return idx;
        }
        return std::nullopt;
    }

    bool has(const K& key) const { return find_idx(key).has_value(); }

    void compact_if_needed() {
        if (entries.size() > 64 && entries.size() > count * 2) {
            std::vector<Entry> fresh;
            fresh.reserve(count);
            buckets.clear();
            for (auto& e : entries) {
                if (e.alive) {
                    size_t idx = fresh.size();
                    int64_t h = py_hash(e.key);
                    fresh.push_back(std::move(e));
                    buckets[h].push_back(idx);
                }
            }
            entries.swap(fresh);
        }
    }

    void put(const K& key, const V& val) {
        auto idx = find_idx(key);
        if (idx.has_value()) {
            entries[*idx].val = val;
            return;
        }
        size_t pos = entries.size();
        entries.push_back(Entry{key, val, true});
        buckets[py_hash(key)].push_back(pos);
        ++count;
    }

    bool erase(const K& key) {
        int64_t h = py_hash(key);
        auto it = buckets.find(h);
        if (it == buckets.end()) return false;
        auto& vec = it->second;
        for (size_t i = 0; i < vec.size(); ++i) {
            size_t idx = vec[i];
            if (entries[idx].alive && py_item_eq(entries[idx].key, key)) {
                entries[idx].alive = false;
                vec.erase(vec.begin() + static_cast<std::ptrdiff_t>(i));
                if (vec.empty()) buckets.erase(it);
                --count;
                compact_if_needed();
                return true;
            }
        }
        return false;
    }

    void clear() {
        entries.clear();
        buckets.clear();
        count = 0;
    }
};

template <typename K, typename V>
inline PyDict<K, V> py_dict_of(std::initializer_list<std::pair<K, V>> pairs) {
    auto d = std::make_shared<PyDictObj<K, V>>();
    for (const auto& [k, v] : pairs) d->put(k, v);
    return d;
}
template <typename K, typename V>
inline PyDict<K, V> py_dict_empty() { return std::make_shared<PyDictObj<K, V>>(); }

template <typename K, typename V>
inline PyDict<K, V> py_dict_from(PyIter<std::tuple<K, V>> pairs) {
    auto d = std::make_shared<PyDictObj<K, V>>();
    while (auto p = pairs.next_opt()) d->put(std::get<0>(*p), std::get<1>(*p));
    return d;
}
template <typename K, typename V>
inline PyDict<K, V> py_dict_from(const PyList<std::tuple<K, V>>& pairs) {
    auto d = std::make_shared<PyDictObj<K, V>>();
    for (const auto& p : *pairs) d->put(std::get<0>(p), std::get<1>(p));
    return d;
}
template <typename K, typename V>
inline PyDict<K, V> py_dict_plain(const PyDict<K, V>& other) {
    auto d = std::make_shared<PyDictObj<K, V>>();
    for (const auto& e : other->entries) if (e.alive) d->put(e.key, e.val);
    return d;
}
template <typename K, typename V>
inline PyDict<K, V> py_dict_copy(const PyDict<K, V>& other) {
    auto d = py_dict_plain(other);
    d->factory = other->factory;
    d->counter = other->counter;
    return d;
}
template <typename K, typename V>
inline PyDict<K, V> py_defaultdict(std::function<V()> factory) {
    auto d = std::make_shared<PyDictObj<K, V>>();
    d->factory = std::move(factory);
    return d;
}

template <typename K, typename V>
inline V py_dict_get(const PyDict<K, V>& d, const K& key) {
    auto idx = d->find_idx(key);
    if (idx.has_value()) return d->entries[*idx].val;
    if constexpr (std::is_same_v<V, int64_t>) {
        if (d->counter) return 0;
    }
    if (!d->factory) throw std::static_pointer_cast<BaseException>(KeyError::create(py_repr(key)));
    V made = d->factory();
    d->put(key, made);
    return made;
}
template <typename K, typename V>
inline void py_dict_set(const PyDict<K, V>& d, const K& key, const V& val) { d->put(key, val); }
template <typename K, typename V>
inline std::optional<V> py_dict_find(const PyDict<K, V>& d, const K& key) {
    auto idx = d->find_idx(key);
    return idx.has_value() ? std::optional<V>(d->entries[*idx].val) : std::nullopt;
}
template <typename K, typename T>
inline std::shared_ptr<T> py_dict_find(const PyDict<K, std::shared_ptr<T>>& d, const K& key) {
    auto idx = d->find_idx(key);
    return idx.has_value() ? d->entries[*idx].val : nullptr;
}
template <typename K, typename T>
inline std::optional<T> py_dict_find(const PyDict<K, std::optional<T>>& d, const K& key) {
    auto idx = d->find_idx(key);
    return idx.has_value() ? d->entries[*idx].val : std::nullopt;
}
template <typename K, typename V>
inline V py_dict_find_opt(const PyDict<K, V>& d, const K& key) {
    auto idx = d->find_idx(key);
    return idx.has_value() ? d->entries[*idx].val : V{};
}
template <typename K, typename V>
inline V py_dict_get_or(const PyDict<K, V>& d, const K& key, const V& other) {
    auto idx = d->find_idx(key);
    return idx.has_value() ? d->entries[*idx].val : other;
}
template <typename K, typename V>
inline bool py_dict_contains(const PyDict<K, V>& d, const K& key) { return d->has(key); }
template <typename K, typename V>
inline void py_dict_del(const PyDict<K, V>& d, const K& key) {
    if (!d->erase(key) && !d->counter) {
        throw std::static_pointer_cast<BaseException>(KeyError::create(py_repr(key)));
    }
}
template <typename K, typename V>
inline V py_dict_pop(const PyDict<K, V>& d, const K& key) {
    auto idx = d->find_idx(key);
    if (!idx.has_value()) throw std::static_pointer_cast<BaseException>(KeyError::create(py_repr(key)));
    V val = d->entries[*idx].val;
    d->erase(key);
    return val;
}
template <typename K, typename V>
inline V py_dict_pop(const PyDict<K, V>& d, const K& key, const V& other) {
    auto idx = d->find_idx(key);
    if (!idx.has_value()) return other;
    V val = d->entries[*idx].val;
    d->erase(key);
    return val;
}
template <typename K, typename V>
inline std::optional<V> py_dict_pop_opt(const PyDict<K, V>& d, const K& key) {
    auto idx = d->find_idx(key);
    if (!idx.has_value()) return std::nullopt;
    V val = d->entries[*idx].val;
    d->erase(key);
    return val;
}
template <typename K, typename V>
inline std::tuple<K, V> py_dict_popitem(const PyDict<K, V>& d) {
    for (size_t i = d->entries.size(); i-- > 0;) {
        if (d->entries[i].alive) {
            std::tuple<K, V> res(d->entries[i].key, d->entries[i].val);
            d->erase(d->entries[i].key);
            return res;
        }
    }
    throw std::static_pointer_cast<BaseException>(KeyError::create("'popitem(): dictionary is empty'"));
}
template <typename K, typename V>
inline V py_dict_setdefault(const PyDict<K, V>& d, const K& key, const V& val) {
    auto idx = d->find_idx(key);
    if (idx.has_value()) return d->entries[*idx].val;
    d->put(key, val);
    return val;
}
template <typename K, typename V>
inline void py_dict_update(const PyDict<K, V>& d, const PyDict<K, V>& other) {
    size_t sz = other->size();
    for (size_t i = 0; i < other->entries.size(); ++i) {
        if (!other->entries[i].alive) continue;
        K k = other->entries[i].key;
        V v = other->entries[i].val;
        d->put(k, v);
        if (other->size() != sz) throw std::static_pointer_cast<BaseException>(RuntimeError::create("dictionary changed size during iteration"));
    }
}
template <typename K, typename V>
inline PyDict<K, V> py_dict_or(const PyDict<K, V>& a, const PyDict<K, V>& b) {
    auto d = py_dict_copy(a);
    py_dict_update(d, b);
    return d;
}
template <typename K, typename V>
inline void py_dict_clear(const PyDict<K, V>& d) { d->clear(); }

template <typename K, typename V>
inline PyIter<K> py_dict_keys(const PyDict<K, V>& d) {
    auto idx = std::make_shared<size_t>(0);
    auto snap = std::make_shared<size_t>(d->size());
    auto started = std::make_shared<bool>(false);
    return PyIter<K>([d, idx, snap, started]() -> std::optional<K> {
        if (*started && d->size() != *snap) {
            throw std::static_pointer_cast<BaseException>(RuntimeError::create("dictionary changed size during iteration"));
        }
        *started = true;
        while (*idx < d->entries.size()) {
            size_t i = (*idx)++;
            if (d->entries[i].alive) return d->entries[i].key;
        }
        return std::nullopt;
    });
}
template <typename K, typename V>
inline PyIter<V> py_dict_values(const PyDict<K, V>& d) {
    auto idx = std::make_shared<size_t>(0);
    auto snap = std::make_shared<size_t>(d->size());
    auto started = std::make_shared<bool>(false);
    return PyIter<V>([d, idx, snap, started]() -> std::optional<V> {
        if (*started && d->size() != *snap) {
            throw std::static_pointer_cast<BaseException>(RuntimeError::create("dictionary changed size during iteration"));
        }
        *started = true;
        while (*idx < d->entries.size()) {
            size_t i = (*idx)++;
            if (d->entries[i].alive) return d->entries[i].val;
        }
        return std::nullopt;
    });
}
template <typename K, typename V>
inline PyIter<std::tuple<K, V>> py_dict_items(const PyDict<K, V>& d) {
    auto idx = std::make_shared<size_t>(0);
    auto snap = std::make_shared<size_t>(d->size());
    auto started = std::make_shared<bool>(false);
    return PyIter<std::tuple<K, V>>([d, idx, snap, started]() -> std::optional<std::tuple<K, V>> {
        if (*started && d->size() != *snap) {
            throw std::static_pointer_cast<BaseException>(RuntimeError::create("dictionary changed size during iteration"));
        }
        *started = true;
        while (*idx < d->entries.size()) {
            size_t i = (*idx)++;
            if (d->entries[i].alive) return std::make_tuple(d->entries[i].key, d->entries[i].val);
        }
        return std::nullopt;
    });
}

// Counter helpers
template <typename K>
inline void py_counter_update(const PyDict<K, int64_t>& d, PyIter<K> items) {
    while (auto x = items.next_opt()) {
        auto idx = d->find_idx(*x);
        if (idx.has_value()) d->entries[*idx].val = py_int_add(d->entries[*idx].val, 1);
        else d->put(*x, 1);
    }
}
template <typename K>
inline PyDict<K, int64_t> py_counter_empty() {
    auto d = std::make_shared<PyDictObj<K, int64_t>>();
    d->counter = true;
    return d;
}
template <typename K>
inline PyDict<K, int64_t> py_counter_from(PyIter<K> items) {
    auto d = py_counter_empty<K>();
    py_counter_update(d, items);
    return d;
}
template <typename K>
inline PyDict<K, int64_t> py_counter_from(const PyList<K>& items) {
    auto d = py_counter_empty<K>();
    for (const auto& x : *items) {
        auto idx = d->find_idx(x);
        if (idx.has_value()) d->entries[*idx].val = py_int_add(d->entries[*idx].val, 1);
        else d->put(x, 1);
    }
    return d;
}
template <typename K>
inline int64_t py_counter_total(const PyDict<K, int64_t>& d) {
    int64_t total = 0;
    for (const auto& e : d->entries) if (e.alive) total = py_int_add(total, e.val);
    return total;
}
template <typename K>
inline PyList<std::tuple<K, int64_t>> py_counter_most_common(const PyDict<K, int64_t>& d, std::optional<int64_t> count = std::nullopt) {
    std::vector<std::tuple<K, int64_t>> rows;
    for (const auto& e : d->entries) if (e.alive) rows.emplace_back(e.key, e.val);
    std::stable_sort(rows.begin(), rows.end(), [](const auto& a, const auto& b) {
        return std::get<1>(a) > std::get<1>(b);
    });
    if (count.has_value()) {
        int64_t n = std::max<int64_t>(0, *count);
        if (static_cast<size_t>(n) < rows.size()) rows.resize(static_cast<size_t>(n));
    }
    return py_list_make(std::move(rows));
}
template <typename K>
inline PyDict<K, int64_t> py_counter_add(const PyDict<K, int64_t>& a, const PyDict<K, int64_t>& b) {
    auto out = py_counter_empty<K>();
    for (const auto& e : a->entries) {
        if (!e.alive) continue;
        auto bi = b->find_idx(e.key);
        int64_t n = py_int_add(e.val, bi.has_value() ? b->entries[*bi].val : 0);
        if (n > 0) out->put(e.key, n);
    }
    for (const auto& e : b->entries) {
        if (e.alive && !a->has(e.key) && e.val > 0) out->put(e.key, e.val);
    }
    return out;
}
template <typename K>
inline PyDict<K, int64_t> py_counter_sub(const PyDict<K, int64_t>& a, const PyDict<K, int64_t>& b) {
    auto out = py_counter_empty<K>();
    for (const auto& e : a->entries) {
        if (!e.alive) continue;
        auto bi = b->find_idx(e.key);
        int64_t n = py_int_sub(e.val, bi.has_value() ? b->entries[*bi].val : 0);
        if (n > 0) out->put(e.key, n);
    }
    for (const auto& e : b->entries) {
        if (e.alive && !a->has(e.key) && e.val < 0) out->put(e.key, py_int_neg(e.val));
    }
    return out;
}

template <typename K, typename V>
inline bool py_eq(const PyDict<K, V>& a, const PyDict<K, V>& b) {
    if (a.get() == b.get()) return true;
    if (!a || !b || a->size() != b->size()) return false;
    for (const auto& e : a->entries) {
        if (!e.alive) continue;
        auto bi = b->find_idx(e.key);
        if (!bi.has_value() || !py_item_eq(e.val, b->entries[*bi].val)) return false;
    }
    return true;
}

template <typename K, typename V>
inline std::string py_repr(const PyDict<K, V>& d) {
    if (!d) return "None";
    if (d->factory) py_trap("the text of a defaultdict");
    if (d->counter) {
        if constexpr (std::is_same_v<V, int64_t>) {
            auto rows = py_counter_most_common(d);
            if (rows->empty()) return "Counter()";
            std::string out = "Counter({";
            for (size_t i = 0; i < rows->size(); ++i) {
                if (i) out += ", ";
                out += py_repr(std::get<0>((*rows)[i])) + ": " + py_repr(std::get<1>((*rows)[i]));
            }
            return out + "})";
        }
    }
    std::string out = "{";
    bool first = true;
    for (const auto& e : d->entries) {
        if (!e.alive) continue;
        if (!first) out += ", ";
        first = false;
        out += py_repr(e.key) + ": " + py_repr(e.val);
    }
    return out + "}";
}

// ---- PySet -----------------------------------------------------------------

template <typename K>
struct PySetObj {
    PyDictObj<K, bool> map;
    size_t size() const { return map.size(); }
};

template <typename K>
inline PySet<K> py_set_empty() { return std::make_shared<PySetObj<K>>(); }
template <typename K>
inline PySet<K> py_set_of(std::initializer_list<K> items) {
    auto s = std::make_shared<PySetObj<K>>();
    for (const auto& x : items) if (!s->map.has(x)) s->map.put(x, true);
    return s;
}
template <typename K>
inline PySet<K> py_set_of(const std::vector<K>& items) {
    auto s = std::make_shared<PySetObj<K>>();
    for (const auto& x : items) if (!s->map.has(x)) s->map.put(x, true);
    return s;
}
template <typename K>
inline PySet<K> py_set_from(PyIter<K> items) {
    auto s = std::make_shared<PySetObj<K>>();
    while (auto x = items.next_opt()) if (!s->map.has(*x)) s->map.put(*x, true);
    return s;
}
template <typename K>
inline PySet<K> py_set_from(const PyList<K>& items) {
    return py_set_of(*items);
}
template <typename K>
inline void py_set_add(const PySet<K>& s, const K& x) { if (!s->map.has(x)) s->map.put(x, true); }
template <typename K>
inline void py_set_discard(const PySet<K>& s, const K& x) { s->map.erase(x); }
template <typename K>
inline void py_set_remove(const PySet<K>& s, const K& x) {
    if (!s->map.erase(x)) throw std::static_pointer_cast<BaseException>(KeyError::create(py_repr(x)));
}
template <typename K>
inline bool py_set_contains(const PySet<K>& s, const K& x) { return s->map.has(x); }
template <typename K>
inline void py_set_clear(const PySet<K>& s) { s->map.clear(); }
template <typename K>
inline PySet<K> py_set_copy(const PySet<K>& s) {
    auto out = std::make_shared<PySetObj<K>>();
    for (const auto& e : s->map.entries) if (e.alive) out->map.put(e.key, true);
    return out;
}
template <typename K>
inline void py_set_update(const PySet<K>& s, PyIter<K> items) {
    while (auto x = items.next_opt()) py_set_add(s, *x);
}
template <typename K>
inline PySet<K> py_set_union(const PySet<K>& s, PyIter<K> items) {
    auto out = py_set_copy(s);
    py_set_update(out, items);
    return out;
}
template <typename K>
inline PySet<K> py_set_intersection(const PySet<K>& s, PyIter<K> items) {
    auto out = py_set_empty<K>();
    while (auto x = items.next_opt()) if (s->map.has(*x)) py_set_add(out, *x);
    return out;
}
template <typename K>
inline PySet<K> py_set_difference(const PySet<K>& s, PyIter<K> items) {
    auto out = py_set_copy(s);
    while (auto x = items.next_opt()) py_set_discard(out, *x);
    return out;
}
template <typename K>
inline PyIter<K> py_set_iter(const PySet<K>& s) {
    auto idx = std::make_shared<size_t>(0);
    auto snap = std::make_shared<size_t>(s->size());
    auto started = std::make_shared<bool>(false);
    return PyIter<K>([s, idx, snap, started]() -> std::optional<K> {
        if (*started && s->size() != *snap) {
            throw std::static_pointer_cast<BaseException>(RuntimeError::create("Set changed size during iteration"));
        }
        *started = true;
        while (*idx < s->map.entries.size()) {
            size_t i = (*idx)++;
            if (s->map.entries[i].alive) return s->map.entries[i].key;
        }
        return std::nullopt;
    });
}
template <typename K>
inline PySet<K> py_set_or(const PySet<K>& a, const PySet<K>& b) { return py_set_union(a, py_set_iter(b)); }
template <typename K>
inline PySet<K> py_set_and(const PySet<K>& a, const PySet<K>& b) { return py_set_intersection(a, py_set_iter(b)); }
template <typename K>
inline PySet<K> py_set_sub(const PySet<K>& a, const PySet<K>& b) { return py_set_difference(a, py_set_iter(b)); }
template <typename K>
inline PySet<K> py_set_xor(const PySet<K>& a, const PySet<K>& b) { return py_set_or(py_set_sub(a, b), py_set_sub(b, a)); }
template <typename K>
inline void py_set_iand(const PySet<K>& a, const PySet<K>& b) {
    std::vector<K> drop;
    for (const auto& e : a->map.entries) if (e.alive && !b->map.has(e.key)) drop.push_back(e.key);
    for (const auto& k : drop) py_set_discard(a, k);
}
template <typename K>
inline void py_set_isub(const PySet<K>& a, const PySet<K>& b) {
    std::vector<K> drop;
    for (const auto& e : b->map.entries) if (e.alive) drop.push_back(e.key);
    for (const auto& k : drop) py_set_discard(a, k);
}
template <typename K>
inline void py_set_ixor(const PySet<K>& a, const PySet<K>& b) {
    std::vector<K> vals;
    for (const auto& e : b->map.entries) if (e.alive) vals.push_back(e.key);
    for (const auto& k : vals) { if (a->map.has(k)) py_set_discard(a, k); else py_set_add(a, k); }
}
template <typename K>
inline bool py_set_issubset(const PySet<K>& a, const PySet<K>& b) {
    for (const auto& e : a->map.entries) if (e.alive && !b->map.has(e.key)) return false;
    return true;
}
template <typename K>
inline bool py_set_issuperset(const PySet<K>& a, const PySet<K>& b) { return py_set_issubset(b, a); }
template <typename K>
inline bool py_set_isdisjoint(const PySet<K>& a, const PySet<K>& b) {
    for (const auto& e : a->map.entries) if (e.alive && b->map.has(e.key)) return false;
    return true;
}
template <typename K> inline bool py_set_le(const PySet<K>& a, const PySet<K>& b) { return py_set_issubset(a, b); }
template <typename K> inline bool py_set_ge(const PySet<K>& a, const PySet<K>& b) { return py_set_issubset(b, a); }
template <typename K> inline bool py_set_lt(const PySet<K>& a, const PySet<K>& b) { return a->size() < b->size() && py_set_issubset(a, b); }
template <typename K> inline bool py_set_gt(const PySet<K>& a, const PySet<K>& b) { return py_set_lt(b, a); }
template <typename K>
inline bool py_eq(const PySet<K>& a, const PySet<K>& b) {
    if (a.get() == b.get()) return true;
    if (!a || !b || a->size() != b->size()) return false;
    return py_set_issubset(a, b);
}
template <typename K>
inline std::string py_repr(const PySet<K>& s) {
    if (!s) return "None";
    if (s->size() == 0) return "set()";
    if (s->size() == 1) {
        for (const auto& e : s->map.entries) if (e.alive) return "{" + py_repr(e.key) + "}";
    }
    py_trap("the printed order of a set");
}

// ---- iterators & functional helpers ----------------------------------------

template <typename T> inline PyIter<T> py_iter(const PyIter<T>& it) { return it; }
template <typename T>
inline PyIter<T> py_iter(const PyList<T>& xs) {
    auto idx = std::make_shared<size_t>(0);
    return PyIter<T>([xs, idx]() -> std::optional<T> {
        if (*idx >= xs->size()) return std::nullopt;
        return (*xs)[(*idx)++];
    });
}
template <typename T>
inline PyIter<T> py_iter(const PyDeque<T>& d) {
    auto idx = std::make_shared<size_t>(0);
    auto snap = std::make_shared<size_t>(d->size());
    auto started = std::make_shared<bool>(false);
    return PyIter<T>([d, idx, snap, started]() -> std::optional<T> {
        if (*started && d->size() != *snap) {
            throw std::static_pointer_cast<BaseException>(RuntimeError::create("deque mutated during iteration"));
        }
        *started = true;
        if (*idx >= d->size()) return std::nullopt;
        return (*d)[(*idx)++];
    });
}
template <typename T>
inline PyIter<T> py_iter(const PyVTuple<T>& t) {
    auto idx = std::make_shared<size_t>(0);
    return PyIter<T>([t, idx]() -> std::optional<T> {
        if (*idx >= t.size()) return std::nullopt;
        return t[(*idx)++];
    });
}
template <typename K, typename V>
inline PyIter<K> py_iter(const PyDict<K, V>& d) { return py_dict_keys(d); }
template <typename K>
inline PyIter<K> py_iter(const PySet<K>& s) { return py_set_iter(s); }
inline PyIter<int64_t> py_iter(const PyBytes& b) {
    auto vec = std::make_shared<std::vector<uint8_t>>(b.items);
    auto idx = std::make_shared<size_t>(0);
    return PyIter<int64_t>([vec, idx]() -> std::optional<int64_t> {
        if (*idx >= vec->size()) return std::nullopt;
        return static_cast<int64_t>((*vec)[(*idx)++]);
    });
}
inline PyIter<std::string> py_code_points(const std::string& s) {
    auto cps = std::make_shared<std::vector<char32_t>>(py_utf8_decode(s));
    auto idx = std::make_shared<size_t>(0);
    return PyIter<std::string>([cps, idx]() -> std::optional<std::string> {
        if (*idx >= cps->size()) return std::nullopt;
        std::string ch;
        py_utf8_push(ch, (*cps)[(*idx)++]);
        return ch;
    });
}
inline PyIter<std::string> py_iter(const std::string& s) { return py_code_points(s); }

template <typename T>
inline auto py_iter_any_order(const T& x) { return py_iter(x); }

template <typename T>
inline T py_next(PyIter<T> it) {
    auto v = it.next_opt();
    if (!v.has_value()) throw std::static_pointer_cast<BaseException>(StopIteration::create(""));
    return *v;
}
template <typename T>
inline std::optional<T> py_next_opt(PyIter<T> it) { return it.next_opt(); }

inline PyIter<int64_t> py_range(int64_t start, int64_t stop, int64_t step = 1) {
    if (step == 0) throw std::static_pointer_cast<BaseException>(ValueError::create("range() arg 3 must not be zero"));
    auto cur = std::make_shared<int64_t>(start);
    return PyIter<int64_t>([cur, stop, step]() -> std::optional<int64_t> {
        int64_t val = *cur;
        if (step > 0 ? val >= stop : val <= stop) return std::nullopt;
        // Avoid overflow on final step
        if ((step > 0 && val <= std::numeric_limits<int64_t>::max() - step) ||
            (step < 0 && val >= std::numeric_limits<int64_t>::min() - step)) {
            *cur = val + step;
        } else {
            *cur = stop;
        }
        return val;
    });
}

template <typename T>
inline PyIter<std::tuple<int64_t, T>> py_enumerate(PyIter<T> items, int64_t start = 0) {
    auto idx = std::make_shared<int64_t>(start);
    return PyIter<std::tuple<int64_t, T>>([items, idx]() -> std::optional<std::tuple<int64_t, T>> {
        auto v = items.next_opt();
        if (!v.has_value()) return std::nullopt;
        int64_t i = *idx;
        *idx = py_int_add(i, 1);
        return std::make_tuple(i, *v);
    });
}

template <typename A, typename B>
inline PyIter<std::tuple<A, B>> py_zip2(PyIter<A> a, PyIter<B> b) {
    return PyIter<std::tuple<A, B>>([a, b]() -> std::optional<std::tuple<A, B>> {
        auto x = a.next_opt();
        if (!x.has_value()) return std::nullopt;
        auto y = b.next_opt();
        if (!y.has_value()) return std::nullopt;
        return std::make_tuple(*x, *y);
    });
}

template <typename A, typename B, typename C>
inline PyIter<std::tuple<A, B, C>> py_zip3(PyIter<A> a, PyIter<B> b, PyIter<C> c) {
    return PyIter<std::tuple<A, B, C>>([a, b, c]() -> std::optional<std::tuple<A, B, C>> {
        auto x = a.next_opt();
        if (!x.has_value()) return std::nullopt;
        auto y = b.next_opt();
        if (!y.has_value()) return std::nullopt;
        auto z = c.next_opt();
        if (!z.has_value()) return std::nullopt;
        return std::make_tuple(*x, *y, *z);
    });
}

template <typename T>
inline PyIter<PyVTuple<T>> py_zip_rows(PyIter<PyList<T>> rows) {
    auto all = std::make_shared<std::vector<PyList<T>>>();
    while (auto r = rows.next_opt()) all->push_back(*r);
    size_t sz = 0;
    if (!all->empty()) {
        sz = (*all)[0]->size();
        for (const auto& r : *all) sz = std::min(sz, r->size());
    }
    auto idx = std::make_shared<size_t>(0);
    return PyIter<PyVTuple<T>>([all, idx, sz]() -> std::optional<PyVTuple<T>> {
        if (*idx >= sz) return std::nullopt;
        std::vector<T> row;
        row.reserve(all->size());
        for (const auto& r : *all) row.push_back((*r)[*idx]);
        ++(*idx);
        return PyVTuple<T>(std::move(row));
    });
}

template <typename F, typename T>
inline auto py_map(F f, PyIter<T> items) {
    using R = decltype(f(std::declval<T>()));
    return PyIter<R>([f, items]() -> std::optional<R> {
        auto v = items.next_opt();
        if (!v.has_value()) return std::nullopt;
        return f(*v);
    });
}

template <typename F, typename T>
inline PyIter<T> py_filter(F f, PyIter<T> items) {
    return PyIter<T>([f, items]() -> std::optional<T> {
        while (auto v = items.next_opt()) {
            if (f(*v)) return *v;
        }
        return std::nullopt;
    });
}

template <typename T>
inline PyIter<T> py_reversed(PyIter<T> items) {
    auto all = std::make_shared<std::vector<T>>();
    while (auto v = items.next_opt()) all->push_back(*v);
    std::reverse(all->begin(), all->end());
    return py_iter_from_vec(all);
}

template <typename T>
inline PyList<T> py_unpack(PyIter<T> items, int64_t count, bool more) {
    auto all = std::make_shared<std::vector<T>>();
    while (auto v = items.next_opt()) all->push_back(*v);
    int64_t got = static_cast<int64_t>(all->size());
    if (got < count) {
        throw std::static_pointer_cast<BaseException>(
            ValueError::create("not enough values to unpack (expected " + std::string(more ? "at least " : "") +
                               std::to_string(count) + ", got " + std::to_string(got) + ")"));
    }
    if (got > count && !more) {
        throw std::static_pointer_cast<BaseException>(
            ValueError::create("too many values to unpack (expected " + std::to_string(count) + ")"));
    }
    return all;
}

// ---- sequence indexing, slicing, methods -----------------------------------

inline size_t py_at(int64_t index, size_t size, const char* what) {
    int64_t n = static_cast<int64_t>(size);
    int64_t i = index < 0 ? index + n : index;
    if (i < 0 || i >= n) throw std::static_pointer_cast<BaseException>(IndexError::create(what));
    return static_cast<size_t>(i);
}

inline std::tuple<int64_t, int64_t, int64_t> py_cut(size_t size, std::optional<int64_t> start, std::optional<int64_t> stop, std::optional<int64_t> step) {
    int64_t n = static_cast<int64_t>(size);
    int64_t by = step.has_value() ? *step : 1;
    if (by == 0) throw std::static_pointer_cast<BaseException>(ValueError::create("slice step cannot be zero"));
    auto fix = [&](std::optional<int64_t> v, int64_t other) -> int64_t {
        if (!v.has_value()) return other;
        int64_t i = *v;
        if (i < 0) {
            if (i < std::numeric_limits<int64_t>::min() + n) i = -1;
            else i += n;
        }
        return by > 0 ? std::min(std::max<int64_t>(i, 0), n) : std::min(std::max<int64_t>(i, -1), n - 1);
    };
    return std::make_tuple(fix(start, by > 0 ? 0 : n - 1), fix(stop, by > 0 ? n : -1), by);
}

template <typename T>
inline std::vector<T> py_sliced_vec(const std::vector<T>& xs, std::optional<int64_t> a, std::optional<int64_t> b, std::optional<int64_t> c) {
    auto [start, stop, by] = py_cut(xs.size(), a, b, c);
    std::vector<T> out;
    if (by == 1) {
        if (stop > start) {
            out.reserve(static_cast<size_t>(stop - start));
            for (int64_t i = start; i < stop; ++i) out.push_back(xs[static_cast<size_t>(i)]);
        }
        return out;
    }
    for (int64_t i = start; by > 0 ? i < stop : i > stop;) {
        out.push_back(xs[static_cast<size_t>(i)]);
        if ((by > 0 && i > std::numeric_limits<int64_t>::max() - by) ||
            (by < 0 && i < std::numeric_limits<int64_t>::min() - by)) break;
        i += by;
    }
    return out;
}

template <typename T> inline T py_list_get(const PyList<T>& xs, int64_t i) { return (*xs)[py_at(i, xs->size(), "list index out of range")]; }
template <typename T> inline void py_list_set(const PyList<T>& xs, int64_t i, const T& x) { (*xs)[py_at(i, xs->size(), "list assignment index out of range")] = x; }
template <typename T> inline void py_list_del(const PyList<T>& xs, int64_t i) { xs->erase(xs->begin() + static_cast<std::ptrdiff_t>(py_at(i, xs->size(), "list assignment index out of range"))); }
template <typename T> inline PyList<T> py_list_slice(const PyList<T>& xs, std::optional<int64_t> a, std::optional<int64_t> b, std::optional<int64_t> c) { return py_list_make(py_sliced_vec(*xs, a, b, c)); }
template <typename T> inline void py_list_set_slice(const PyList<T>& xs, std::optional<int64_t> a, std::optional<int64_t> b, PyIter<T> items) {
    std::vector<T> all;
    while (auto v = items.next_opt()) all.push_back(*v);
    auto [start, stop, by] = py_cut(xs->size(), a, b, std::nullopt);
    (void)by;
    auto it_start = xs->begin() + static_cast<std::ptrdiff_t>(start);
    auto it_stop = xs->begin() + static_cast<std::ptrdiff_t>(std::max(start, stop));
    xs->erase(it_start, it_stop);
    xs->insert(xs->begin() + static_cast<std::ptrdiff_t>(start), all.begin(), all.end());
}
template <typename T> inline PyList<T> py_list_from(PyIter<T> items) {
    auto out = std::make_shared<std::vector<T>>();
    while (auto v = items.next_opt()) out->push_back(*v);
    return out;
}
template <typename T> inline void py_list_append(const PyList<T>& xs, const T& x) { xs->push_back(x); }
template <typename T> inline void py_list_extend(const PyList<T>& xs, PyIter<T> items) {
    std::vector<T> all;
    while (auto v = items.next_opt()) all.push_back(*v);
    xs->insert(xs->end(), all.begin(), all.end());
}
template <typename T> inline void py_list_insert(const PyList<T>& xs, int64_t i, const T& x) {
    int64_t n = static_cast<int64_t>(xs->size());
    int64_t at = i < 0 ? std::max<int64_t>(0, i + n) : std::min<int64_t>(i, n);
    xs->insert(xs->begin() + static_cast<std::ptrdiff_t>(at), x);
}
template <typename T> inline T py_list_pop(const PyList<T>& xs) {
    if (xs->empty()) throw std::static_pointer_cast<BaseException>(IndexError::create("pop from empty list"));
    T v = xs->back();
    xs->pop_back();
    return v;
}
template <typename T> inline T py_list_pop(const PyList<T>& xs, int64_t i) {
    if (xs->empty()) throw std::static_pointer_cast<BaseException>(IndexError::create("pop from empty list"));
    size_t idx = py_at(i, xs->size(), "pop index out of range");
    T v = (*xs)[idx];
    xs->erase(xs->begin() + static_cast<std::ptrdiff_t>(idx));
    return v;
}
template <typename T>
inline int64_t py_list_index(const PyList<T>& xs, const T& x, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    auto [from, to, by] = py_cut(xs->size(), a, b, std::nullopt);
    (void)by;
    for (int64_t i = from; i < to; ++i) if (py_item_eq((*xs)[static_cast<size_t>(i)], x)) return i;
    throw std::static_pointer_cast<BaseException>(ValueError::create(py_repr(x) + " is not in list"));
}
template <typename T> inline void py_list_remove(const PyList<T>& xs, const T& x) {
    for (size_t i = 0; i < xs->size(); ++i) {
        if (py_item_eq((*xs)[i], x)) { xs->erase(xs->begin() + static_cast<std::ptrdiff_t>(i)); return; }
    }
    throw std::static_pointer_cast<BaseException>(ValueError::create("list.remove(x): x not in list"));
}
template <typename T> inline int64_t py_list_count(const PyList<T>& xs, const T& x) {
    int64_t n = 0;
    for (const auto& y : *xs) if (py_item_eq(y, x)) ++n;
    return n;
}
template <typename T> inline bool py_list_contains(const PyList<T>& xs, const T& x) {
    for (const auto& y : *xs) if (py_item_eq(y, x)) return true;
    return false;
}
template <typename T> inline void py_list_reverse(const PyList<T>& xs) { std::reverse(xs->begin(), xs->end()); }
template <typename T> inline void py_list_clear(const PyList<T>& xs) { xs->clear(); }
template <typename T> inline PyList<T> py_list_copy(const PyList<T>& xs) { return std::make_shared<std::vector<T>>(*xs); }
template <typename T> inline PyList<T> py_list_concat(const PyList<T>& a, const PyList<T>& b) {
    auto out = std::make_shared<std::vector<T>>();
    out->reserve(a->size() + b->size());
    out->insert(out->end(), a->begin(), a->end());
    out->insert(out->end(), b->begin(), b->end());
    return out;
}
template <typename T> inline PyList<T> py_list_repeat(const PyList<T>& xs, int64_t n) {
    auto out = std::make_shared<std::vector<T>>();
    if (n > 0 && !xs->empty()) {
        out->reserve(xs->size() * static_cast<size_t>(n));
        for (int64_t i = 0; i < n; ++i) out->insert(out->end(), xs->begin(), xs->end());
    }
    return out;
}

// vtuple
template <typename T> inline T py_vtuple_get(const PyVTuple<T>& t, int64_t i) { return t[py_at(i, t.size(), "tuple index out of range")]; }
template <typename T> inline PyVTuple<T> py_vtuple_slice(const PyVTuple<T>& t, std::optional<int64_t> a, std::optional<int64_t> b, std::optional<int64_t> c) {
    return PyVTuple<T>(py_sliced_vec(*t.items, a, b, c));
}
template <typename T> inline PyVTuple<T> py_vtuple_from(PyIter<T> items) {
    std::vector<T> out;
    while (auto v = items.next_opt()) out.push_back(*v);
    return PyVTuple<T>(std::move(out));
}
template <typename T> inline int64_t py_vtuple_index(const PyVTuple<T>& t, const T& x) {
    for (size_t i = 0; i < t.size(); ++i) if (py_item_eq(t[i], x)) return static_cast<int64_t>(i);
    throw std::static_pointer_cast<BaseException>(ValueError::create("tuple.index(x): x not in tuple"));
}
template <typename T> inline int64_t py_vtuple_count(const PyVTuple<T>& t, const T& x) {
    int64_t n = 0;
    for (size_t i = 0; i < t.size(); ++i) if (py_item_eq(t[i], x)) ++n;
    return n;
}
template <typename T> inline bool py_vtuple_contains(const PyVTuple<T>& t, const T& x) {
    for (size_t i = 0; i < t.size(); ++i) if (py_item_eq(t[i], x)) return true;
    return false;
}
template <typename T> inline PyVTuple<T> py_vtuple_concat(const PyVTuple<T>& a, const PyVTuple<T>& b) {
    std::vector<T> out;
    out.reserve(a.size() + b.size());
    out.insert(out.end(), a.items->begin(), a.items->end());
    out.insert(out.end(), b.items->begin(), b.items->end());
    return PyVTuple<T>(std::move(out));
}
template <typename T> inline PyVTuple<T> py_vtuple_repeat(const PyVTuple<T>& t, int64_t n) {
    std::vector<T> out;
    if (n > 0 && t.size() > 0) {
        out.reserve(t.size() * static_cast<size_t>(n));
        for (int64_t i = 0; i < n; ++i) out.insert(out.end(), t.items->begin(), t.items->end());
    }
    return PyVTuple<T>(std::move(out));
}

// bytes & bytearray
inline int64_t py_bytes_get(const PyBytes& b, int64_t i) { return static_cast<int64_t>(b.items[py_at(i, b.items.size(), "index out of range")]); }
inline PyBytes py_bytes_slice(const PyBytes& b, std::optional<int64_t> a, std::optional<int64_t> b2, std::optional<int64_t> c) {
    return PyBytes(py_sliced_vec(b.items, a, b2, c));
}
inline PyBytes py_bytes_concat(const PyBytes& a, const PyBytes& b) {
    std::vector<uint8_t> out;
    out.reserve(a.items.size() + b.items.size());
    out.insert(out.end(), a.items.begin(), a.items.end());
    out.insert(out.end(), b.items.begin(), b.items.end());
    return PyBytes(std::move(out));
}
inline PyBytes py_bytes_repeat(const PyBytes& b, int64_t n) {
    std::vector<uint8_t> out;
    if (n > 0 && !b.items.empty()) {
        out.reserve(b.items.size() * static_cast<size_t>(n));
        for (int64_t i = 0; i < n; ++i) out.insert(out.end(), b.items.begin(), b.items.end());
    }
    return PyBytes(std::move(out));
}
inline bool py_bytes_contains(const PyBytes& b, int64_t x) {
    if (x < 0 || x > 255) throw std::static_pointer_cast<BaseException>(ValueError::create("byte must be in range(0, 256)"));
    return std::find(b.items.begin(), b.items.end(), static_cast<uint8_t>(x)) != b.items.end();
}
inline bool py_bytes_contains(const PyBytes& b, const PyBytes& sub) {
    if (sub.items.empty()) return true;
    return std::search(b.items.begin(), b.items.end(), sub.items.begin(), sub.items.end()) != b.items.end();
}
inline int64_t py_byte(int64_t n) {
    if (n < 0 || n > 255) throw std::static_pointer_cast<BaseException>(ValueError::create("byte must be in range(0, 256)"));
    return n;
}
inline PyList<int64_t> py_bytearray_zero(int64_t n) {
    if (n < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("negative count"));
    return std::make_shared<std::vector<int64_t>>(static_cast<size_t>(n), 0);
}
inline PyList<int64_t> py_bytearray_from(PyIter<int64_t> items) {
    auto out = std::make_shared<std::vector<int64_t>>();
    while (auto n = items.next_opt()) out->push_back(py_byte(*n));
    return out;
}
inline void py_bytearray_append(const PyList<int64_t>& xs, int64_t n) { xs->push_back(py_byte(n)); }
inline void py_bytearray_extend(const PyList<int64_t>& xs, PyIter<int64_t> items) {
    std::vector<int64_t> all;
    while (auto n = items.next_opt()) all.push_back(py_byte(*n));
    xs->insert(xs->end(), all.begin(), all.end());
}
inline void py_bytearray_set(const PyList<int64_t>& xs, int64_t i, int64_t n) { py_list_set(xs, i, py_byte(n)); }
inline PyBytes py_bytes_zero(int64_t n) {
    if (n < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("negative count"));
    return PyBytes(std::vector<uint8_t>(static_cast<size_t>(n), 0));
}
inline PyBytes py_bytes_from(PyIter<int64_t> items) {
    std::vector<uint8_t> out;
    while (auto n = items.next_opt()) {
        if (*n < 0 || *n > 255) throw std::static_pointer_cast<BaseException>(ValueError::create("bytes must be in range(0, 256)"));
        out.push_back(static_cast<uint8_t>(*n));
    }
    return PyBytes(std::move(out));
}
inline PyBytes py_bytes_from(const PyList<int64_t>& items) {
    std::vector<uint8_t> out;
    out.reserve(items->size());
    for (int64_t n : *items) {
        if (n < 0 || n > 255) throw std::static_pointer_cast<BaseException>(ValueError::create("bytes must be in range(0, 256)"));
        out.push_back(static_cast<uint8_t>(n));
    }
    return PyBytes(std::move(out));
}
inline std::string py_bytes_hex(const PyBytes& b) {
    static constexpr char HEX[] = "0123456789abcdef";
    std::string out;
    out.reserve(b.items.size() * 2);
    for (uint8_t n : b.items) { out.push_back(HEX[n >> 4]); out.push_back(HEX[n & 15]); }
    return out;
}
inline std::string py_bytes_decode_latin1(const PyBytes& b) {
    std::string out;
    for (uint8_t n : b.items) py_utf8_push(out, n);
    return out;
}
inline std::string py_bytes_decode_ascii(const PyBytes& b) {
    for (uint8_t n : b.items) if (n > 127) py_trap("bytes that are not ascii");
    return std::string(b.items.begin(), b.items.end());
}
inline std::string py_bytes_decode_utf8(const PyBytes& b) {
    std::string s(b.items.begin(), b.items.end());
    (void)py_utf8_decode(s); // validate
    return s;
}

// deque
template <typename T> inline PyDeque<T> py_deque_empty() { return std::make_shared<std::deque<T>>(); }
template <typename T> inline PyDeque<T> py_deque_from(PyIter<T> items) {
    auto d = std::make_shared<std::deque<T>>();
    while (auto v = items.next_opt()) d->push_back(*v);
    return d;
}
template <typename T> inline PyDeque<T> py_deque_from(const PyList<T>& items) {
    return std::make_shared<std::deque<T>>(items->begin(), items->end());
}
template <typename T> inline T py_deque_get(const PyDeque<T>& d, int64_t i) { return (*d)[py_at(i, d->size(), "deque index out of range")]; }
template <typename T> inline void py_deque_set(const PyDeque<T>& d, int64_t i, const T& x) { (*d)[py_at(i, d->size(), "deque index out of range")] = x; }
template <typename T> inline void py_deque_append(const PyDeque<T>& d, const T& x) { d->push_back(x); }
template <typename T> inline void py_deque_appendleft(const PyDeque<T>& d, const T& x) { d->push_front(x); }
template <typename T> inline T py_deque_pop(const PyDeque<T>& d) {
    if (d->empty()) throw std::static_pointer_cast<BaseException>(IndexError::create("pop from an empty deque"));
    T v = d->back();
    d->pop_back();
    return v;
}
template <typename T> inline T py_deque_popleft(const PyDeque<T>& d) {
    if (d->empty()) throw std::static_pointer_cast<BaseException>(IndexError::create("pop from an empty deque"));
    T v = d->front();
    d->pop_front();
    return v;
}
template <typename T> inline void py_deque_extend(const PyDeque<T>& d, PyIter<T> items) {
    std::vector<T> all;
    while (auto v = items.next_opt()) all.push_back(*v);
    for (const auto& x : all) d->push_back(x);
}
template <typename T> inline void py_deque_extendleft(const PyDeque<T>& d, PyIter<T> items) {
    std::vector<T> all;
    while (auto v = items.next_opt()) all.push_back(*v);
    for (const auto& x : all) d->push_front(x);
}
template <typename T> inline void py_deque_clear(const PyDeque<T>& d) { d->clear(); }
template <typename T> inline PyDeque<T> py_deque_copy(const PyDeque<T>& d) { return std::make_shared<std::deque<T>>(*d); }
template <typename T> inline void py_deque_reverse(const PyDeque<T>& d) { std::reverse(d->begin(), d->end()); }
template <typename T> inline int64_t py_deque_count(const PyDeque<T>& d, const T& x) {
    int64_t n = 0;
    for (const auto& y : *d) if (py_item_eq(y, x)) ++n;
    return n;
}
template <typename T> inline bool py_deque_contains(const PyDeque<T>& d, const T& x) {
    for (const auto& y : *d) if (py_item_eq(y, x)) return true;
    return false;
}
template <typename T> inline void py_deque_rotate(const PyDeque<T>& d, int64_t n = 1) {
    if (d->empty()) return;
    int64_t sz = static_cast<int64_t>(d->size());
    int64_t by = py_int_mod(n, sz);
    std::rotate(d->begin(), d->end() - static_cast<std::ptrdiff_t>(by), d->end());
}

// generic iter_contains
template <typename T>
inline bool py_iter_contains(PyIter<T> items, const T& x) {
    while (auto y = items.next_opt()) if (py_item_eq(*y, x)) return true;
    return false;
}

// ---- len & truth -----------------------------------------------------------

inline int64_t py_len(const std::string& s) { return static_cast<int64_t>(py_utf8_len(s)); }
inline int64_t py_len(const PyBytes& b) { return static_cast<int64_t>(b.items.size()); }
template <typename T> inline int64_t py_len(const PyList<T>& xs) { return static_cast<int64_t>(xs->size()); }
template <typename T> inline int64_t py_len(const PyDeque<T>& d) { return static_cast<int64_t>(d->size()); }
template <typename T> inline int64_t py_len(const PyVTuple<T>& t) { return static_cast<int64_t>(t.size()); }
template <typename... Ts> inline int64_t py_len(const std::tuple<Ts...>&) { return static_cast<int64_t>(sizeof...(Ts)); }
template <typename K, typename V> inline int64_t py_len(const PyDict<K, V>& d) { return static_cast<int64_t>(d->size()); }
template <typename K> inline int64_t py_len(const PySet<K>& s) { return static_cast<int64_t>(s->size()); }

inline bool py_truth(std::nullptr_t) { return false; }
inline bool py_truth(bool b) { return b; }
inline bool py_truth(int64_t x) { return x != 0; }
inline bool py_truth(double x) { return x != 0.0; }
inline bool py_truth(const PyNum& x) { return x.is_int() ? std::get<int64_t>(x.v) != 0 : std::get<double>(x.v) != 0.0; }
inline bool py_truth(const std::string& s) { return !s.empty(); }
inline bool py_truth(const PyBytes& b) { return !b.items.empty(); }
template <typename T> inline bool py_truth(const std::optional<T>& o) { return o.has_value() && py_truth(*o); }
template <typename T> inline bool py_truth(const std::shared_ptr<T>& p) { return p != nullptr; }
template <typename T> inline bool py_truth(const PyList<T>& xs) { return xs && !xs->empty(); }
template <typename T> inline bool py_truth(const PyDeque<T>& d) { return d && !d->empty(); }
template <typename T> inline bool py_truth(const PyVTuple<T>& t) { return t.size() != 0; }
template <typename... Ts> inline bool py_truth(const std::tuple<Ts...>&) { return sizeof...(Ts) != 0; }
template <typename K, typename V> inline bool py_truth(const PyDict<K, V>& d) { return d && d->size() != 0; }
template <typename K> inline bool py_truth(const PySet<K>& s) { return s && s->size() != 0; }

// ---- sort, min, max, sum ---------------------------------------------------

template <typename T>
inline PyList<T> py_sorted(PyIter<T> items, bool back) {
    auto out = py_list_from(items);
    if (back) std::reverse(out->begin(), out->end());
    std::stable_sort(out->begin(), out->end(), [](const T& a, const T& b) { return py_lt(a, b); });
    if (back) std::reverse(out->begin(), out->end());
    return out;
}
template <typename T, typename F>
inline PyList<T> py_sorted_by(PyIter<T> items, F key, bool back) {
    using K = decltype(key(std::declval<T>()));
    std::vector<std::pair<K, T>> rows;
    while (auto x = items.next_opt()) rows.emplace_back(key(*x), *x);
    if (back) std::reverse(rows.begin(), rows.end());
    std::stable_sort(rows.begin(), rows.end(), [](const auto& a, const auto& b) { return py_lt(a.first, b.first); });
    if (back) std::reverse(rows.begin(), rows.end());
    auto out = std::make_shared<std::vector<T>>();
    out->reserve(rows.size());
    for (auto& r : rows) out->push_back(std::move(r.second));
    return out;
}
template <typename T>
inline void py_list_sort(const PyList<T>& xs, bool back) {
    if (back) std::reverse(xs->begin(), xs->end());
    std::stable_sort(xs->begin(), xs->end(), [](const T& a, const T& b) { return py_lt(a, b); });
    if (back) std::reverse(xs->begin(), xs->end());
}
template <typename T, typename F>
inline void py_list_sort_by(const PyList<T>& xs, F key, bool back) {
    using K = decltype(key(std::declval<T>()));
    std::vector<std::pair<K, T>> rows;
    rows.reserve(xs->size());
    for (const auto& x : *xs) rows.emplace_back(key(x), x);
    if (back) std::reverse(rows.begin(), rows.end());
    std::stable_sort(rows.begin(), rows.end(), [](const auto& a, const auto& b) { return py_lt(a.first, b.first); });
    if (back) std::reverse(rows.begin(), rows.end());
    for (size_t i = 0; i < rows.size(); ++i) (*xs)[i] = std::move(rows[i].second);
}

template <typename T>
inline T py_min(PyIter<T> items) {
    auto best = items.next_opt();
    if (!best.has_value()) throw std::static_pointer_cast<BaseException>(ValueError::create("min() iterable argument is empty"));
    while (auto x = items.next_opt()) if (py_lt(*x, *best)) best = *x;
    return *best;
}
template <typename T>
inline T py_max(PyIter<T> items) {
    auto best = items.next_opt();
    if (!best.has_value()) throw std::static_pointer_cast<BaseException>(ValueError::create("max() iterable argument is empty"));
    while (auto x = items.next_opt()) if (py_gt(*x, *best)) best = *x;
    return *best;
}
template <typename T, typename F>
inline T py_min_by(PyIter<T> items, F key) {
    auto best = items.next_opt();
    if (!best.has_value()) throw std::static_pointer_cast<BaseException>(ValueError::create("min() iterable argument is empty"));
    auto top = key(*best);
    while (auto x = items.next_opt()) { auto k = key(*x); if (py_lt(k, top)) { best = *x; top = k; } }
    return *best;
}
template <typename T, typename F>
inline T py_max_by(PyIter<T> items, F key) {
    auto best = items.next_opt();
    if (!best.has_value()) throw std::static_pointer_cast<BaseException>(ValueError::create("max() iterable argument is empty"));
    auto top = key(*best);
    while (auto x = items.next_opt()) { auto k = key(*x); if (py_gt(k, top)) { best = *x; top = k; } }
    return *best;
}
template <typename T>
inline std::optional<T> py_min_opt(PyIter<T> items) {
    auto best = items.next_opt();
    if (!best.has_value()) return std::nullopt;
    while (auto x = items.next_opt()) if (py_lt(*x, *best)) best = *x;
    return best;
}
template <typename T>
inline std::optional<T> py_max_opt(PyIter<T> items) {
    auto best = items.next_opt();
    if (!best.has_value()) return std::nullopt;
    while (auto x = items.next_opt()) if (py_gt(*x, *best)) best = *x;
    return best;
}
template <typename T, typename F>
inline std::optional<T> py_min_opt_by(PyIter<T> items, F key) {
    auto best = items.next_opt();
    if (!best.has_value()) return std::nullopt;
    auto top = key(*best);
    while (auto x = items.next_opt()) { auto k = key(*x); if (py_lt(k, top)) { best = *x; top = k; } }
    return best;
}
template <typename T, typename F>
inline std::optional<T> py_max_opt_by(PyIter<T> items, F key) {
    auto best = items.next_opt();
    if (!best.has_value()) return std::nullopt;
    auto top = key(*best);
    while (auto x = items.next_opt()) { auto k = key(*x); if (py_gt(k, top)) { best = *x; top = k; } }
    return best;
}

inline int64_t py_sum_int(PyIter<int64_t> items, int64_t start) {
    int64_t total = start;
    while (auto x = items.next_opt()) total = py_int_add(total, *x);
    return total;
}
inline int64_t py_sum_bool(PyIter<bool> items, int64_t start) {
    int64_t total = start;
    while (auto x = items.next_opt()) if (*x) total = py_int_add(total, 1);
    return total;
}
inline double py_sum_float(PyIter<double> items, double start) {
    double total = start, lost = 0.0;
    while (auto x = items.next_opt()) {
        double v = *x, t = total + v;
        lost += std::fabs(total) >= std::fabs(v) ? (total - t) + v : (v - t) + total;
        total = t;
    }
    return (lost != 0.0 && std::isfinite(lost)) ? total + lost : total;
}
// The sum of no floats is the int it starts from.
inline PyNum py_sum_real(PyIter<double> items, const PyNum& start) {
    auto x = items.next_opt();
    if (!x) return start;
    double begin = start.as_float(), total = begin + *x;
    double lost = std::fabs(begin) >= std::fabs(*x) ? (begin - total) + *x : (*x - total) + begin;
    while ((x = items.next_opt())) {
        double v = *x, t = total + v;
        lost += std::fabs(total) >= std::fabs(v) ? (total - t) + v : (v - t) + total;
        total = t;
    }
    return PyNum((lost != 0.0 && std::isfinite(lost)) ? total + lost : total);
}
inline PyNum py_sum_num(PyIter<PyNum> items, const PyNum& start) {
    int64_t whole = start.is_int() ? std::get<int64_t>(start.v) : 0;
    double total = start.is_float() ? std::get<double>(start.v) : 0.0;
    double lost = 0.0;
    bool real = start.is_float();
    while (auto x = items.next_opt()) {
        if (!real && x->is_int()) { whole = py_int_add(whole, std::get<int64_t>(x->v)); continue; }
        if (!real) { real = true; total = static_cast<double>(whole); }
        double v = x->as_float(), t = total + v;
        if (x->is_float()) lost += std::fabs(total) >= std::fabs(v) ? (total - t) + v : (v - t) + total;
        total = t;
    }
    if (!real) return PyNum(whole);
    return PyNum((lost != 0.0 && std::isfinite(lost)) ? total + lost : total);
}

// ---- string methods --------------------------------------------------------

inline std::string py_str_get(const std::string& s, int64_t i) {
    if (py_is_ascii(s)) {
        char c = s[py_at(i, s.size(), "string index out of range")];
        return std::string(1, c);
    }
    auto cps = py_utf8_decode(s);
    std::string out;
    py_utf8_push(out, cps[py_at(i, cps.size(), "string index out of range")]);
    return out;
}

inline std::string py_str_slice(const std::string& s, std::optional<int64_t> a, std::optional<int64_t> b, std::optional<int64_t> c) {
    if (py_is_ascii(s)) {
        auto [start, stop, by] = py_cut(s.size(), a, b, c);
        if (by == 1) return stop > start ? s.substr(static_cast<size_t>(start), static_cast<size_t>(stop - start)) : "";
        std::string out;
        for (int64_t i = start; by > 0 ? i < stop : i > stop;) {
            out.push_back(s[static_cast<size_t>(i)]);
            if ((by > 0 && i > std::numeric_limits<int64_t>::max() - by) ||
                (by < 0 && i < std::numeric_limits<int64_t>::min() - by)) break;
            i += by;
        }
        return out;
    }
    auto cps = py_utf8_decode(s);
    auto sub = py_sliced_vec(cps, a, b, c);
    return py_utf8_encode(sub);
}

inline std::string py_str_concat(const std::string& a, const std::string& b) { return a + b; }
inline std::string py_str_repeat(const std::string& s, int64_t n) {
    if (n <= 0 || s.empty()) return "";
    std::string out;
    out.reserve(s.size() * static_cast<size_t>(n));
    for (int64_t i = 0; i < n; ++i) out += s;
    return out;
}
inline bool py_str_contains(const std::string& s, const std::string& sub) { return s.find(sub) != std::string::npos; }

inline std::string py_str_lstrip(const std::string& s) {
    auto cps = py_utf8_decode(s);
    size_t i = 0;
    while (i < cps.size() && py_is_space_cp(cps[i])) ++i;
    return py_utf8_encode(cps, i);
}
inline std::string py_str_lstrip(const std::string& s, const std::string& chars) {
    auto cps = py_utf8_decode(s);
    auto cs = py_utf8_decode(chars);
    size_t i = 0;
    while (i < cps.size() && std::find(cs.begin(), cs.end(), cps[i]) != cs.end()) ++i;
    return py_utf8_encode(cps, i);
}
inline std::string py_str_rstrip(const std::string& s) {
    auto cps = py_utf8_decode(s);
    size_t i = cps.size();
    while (i > 0 && py_is_space_cp(cps[i - 1])) --i;
    return py_utf8_encode(cps, 0, i);
}
inline std::string py_str_rstrip(const std::string& s, const std::string& chars) {
    auto cps = py_utf8_decode(s);
    auto cs = py_utf8_decode(chars);
    size_t i = cps.size();
    while (i > 0 && std::find(cs.begin(), cs.end(), cps[i - 1]) != cs.end()) --i;
    return py_utf8_encode(cps, 0, i);
}
inline std::string py_str_strip(const std::string& s) { return py_str_rstrip(py_str_lstrip(s)); }
inline std::string py_str_strip(const std::string& s, const std::string& chars) { return py_str_rstrip(py_str_lstrip(s, chars), chars); }

inline PyList<std::string> py_str_split(const std::string& s, std::optional<std::string> sep = std::nullopt, std::optional<int64_t> most = std::nullopt) {
    auto out = std::make_shared<std::vector<std::string>>();
    int64_t left = (!most.has_value() || *most < 0) ? std::numeric_limits<int64_t>::max() : *most;
    if (!sep.has_value()) {
        auto cps = py_utf8_decode(s);
        size_t i = 0, n = cps.size();
        while (i < n && py_is_space_cp(cps[i])) ++i;
        while (i < n) {
            if (left == 0) {
                size_t end = n;
                while (end > i && py_is_space_cp(cps[end - 1])) --end;
                out->push_back(py_utf8_encode(cps, i, end));
                break;
            }
            size_t j = i;
            while (j < n && !py_is_space_cp(cps[j])) ++j;
            out->push_back(py_utf8_encode(cps, i, j));
            --left;
            i = j;
            while (i < n && py_is_space_cp(cps[i])) ++i;
        }
        return out;
    }
    const std::string& d = *sep;
    if (d.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("empty separator"));
    size_t at = 0;
    while (left > 0) {
        size_t pos = s.find(d, at);
        if (pos == std::string::npos) break;
        out->push_back(s.substr(at, pos - at));
        at = pos + d.size();
        --left;
    }
    out->push_back(s.substr(at));
    return out;
}

inline PyList<std::string> py_str_rsplit(const std::string& s, std::optional<std::string> sep = std::nullopt, std::optional<int64_t> most = std::nullopt) {
    if (!most.has_value() || *most < 0) return py_str_split(s, sep, std::nullopt);
    if (!sep.has_value()) py_trap("rsplit by spaces with a limit");
    const std::string& d = *sep;
    if (d.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("empty separator"));
    auto out = std::make_shared<std::vector<std::string>>();
    size_t end = s.size();
    for (int64_t left = *most; left > 0; --left) {
        if (end < d.size()) break;
        size_t pos = s.rfind(d, end - d.size());
        if (pos == std::string::npos) break;
        out->push_back(s.substr(pos + d.size(), end - (pos + d.size())));
        end = pos;
    }
    out->push_back(s.substr(0, end));
    std::reverse(out->begin(), out->end());
    return out;
}

inline PyList<std::string> py_str_splitlines(const std::string& s) {
    auto out = std::make_shared<std::vector<std::string>>();
    auto cps = py_utf8_decode(s);
    size_t i = 0, start = 0, n = cps.size();
    while (i < n) {
        char32_t c = cps[i];
        if (c == '\r') {
            out->push_back(py_utf8_encode(cps, start, i));
            i += (i + 1 < n && cps[i + 1] == '\n') ? 2 : 1;
            start = i;
        } else if (c == '\n' || c == 0x0B || c == 0x0C || c == 0x1C || c == 0x1D || c == 0x1E || c == 0x85 || c == 0x2028 || c == 0x2029) {
            out->push_back(py_utf8_encode(cps, start, i));
            ++i;
            start = i;
        } else {
            ++i;
        }
    }
    if (start < n) out->push_back(py_utf8_encode(cps, start, n));
    return out;
}

inline std::string py_str_join(const std::string& sep, PyIter<std::string> items) {
    std::string out;
    bool first = true;
    while (auto s = items.next_opt()) {
        if (!first) out += sep;
        first = false;
        out += *s;
    }
    return out;
}
inline std::string py_str_join(const std::string& sep, const PyList<std::string>& items) {
    std::string out;
    for (size_t i = 0; i < items->size(); ++i) {
        if (i) out += sep;
        out += (*items)[i];
    }
    return out;
}

inline std::string py_str_replace(const std::string& s, const std::string& a, const std::string& b, std::optional<int64_t> most = std::nullopt) {
    int64_t left = (!most.has_value() || *most < 0) ? std::numeric_limits<int64_t>::max() : *most;
    if (a.empty()) {
        auto cps = py_utf8_decode(s);
        std::string out;
        for (size_t i = 0; i <= cps.size(); ++i) {
            if (left > 0) { out += b; --left; }
            if (i < cps.size()) py_utf8_push(out, cps[i]);
        }
        return out;
    }
    std::string out;
    size_t at = 0;
    while (left > 0) {
        size_t pos = s.find(a, at);
        if (pos == std::string::npos) break;
        out.append(s, at, pos - at);
        out += b;
        at = pos + a.size();
        --left;
    }
    out.append(s, at, s.size() - at);
    return out;
}

inline int64_t py_str_found(const std::string& s, const std::string& sub, std::optional<int64_t> a, std::optional<int64_t> b, bool last) {
    auto cps = py_utf8_decode(s);
    size_t sz = cps.size();
    auto [from, to, by] = py_cut(sz, a, b, std::nullopt);
    (void)by;
    if (a.has_value() && *a > static_cast<int64_t>(sz)) return -1;
    if (to < from) return -1;
    std::string part = py_utf8_encode(cps, static_cast<size_t>(from), static_cast<size_t>(to));
    size_t pos = last ? part.rfind(sub) : part.find(sub);
    if (pos == std::string::npos) return -1;
    return from + static_cast<int64_t>(py_utf8_len(part.substr(0, pos)));
}
inline int64_t py_str_find(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    return py_str_found(s, sub, a, b, false);
}
inline int64_t py_str_rfind(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    return py_str_found(s, sub, a, b, true);
}
inline int64_t py_str_index(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    int64_t i = py_str_found(s, sub, a, b, false);
    if (i < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("substring not found"));
    return i;
}
inline int64_t py_str_rindex(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    int64_t i = py_str_found(s, sub, a, b, true);
    if (i < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("substring not found"));
    return i;
}
inline int64_t py_str_count(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt, std::optional<int64_t> b = std::nullopt) {
    auto cps = py_utf8_decode(s);
    int64_t sz = static_cast<int64_t>(cps.size());
    auto [from, to, by] = py_cut(cps.size(), a, b, std::nullopt);
    (void)by;
    if ((a.has_value() && *a > sz) || to < from) return 0;
    if (sub.empty()) return (to - from) + 1;
    std::string part = py_utf8_encode(cps, static_cast<size_t>(from), static_cast<size_t>(to));
    int64_t n = 0;
    size_t pos = 0;
    while ((pos = part.find(sub, pos)) != std::string::npos) {
        ++n;
        pos += sub.size();
    }
    return n;
}

inline bool py_str_startswith(const std::string& s, const std::string& sub, std::optional<int64_t> a = std::nullopt) {
    if (!a.has_value()) return s.size() >= sub.size() && s.compare(0, sub.size(), sub) == 0;
    int64_t sz = py_len(s);
    if (*a > sz) return false;
    std::string part = py_str_slice(s, *a, std::nullopt, std::nullopt);
    return part.size() >= sub.size() && part.compare(0, sub.size(), sub) == 0;
}
inline bool py_str_endswith(const std::string& s, const std::string& sub) {
    return s.size() >= sub.size() && s.compare(s.size() - sub.size(), sub.size(), sub) == 0;
}
inline std::string py_str_removeprefix(const std::string& s, const std::string& sub) {
    return py_str_startswith(s, sub) ? s.substr(sub.size()) : s;
}
inline std::string py_str_removesuffix(const std::string& s, const std::string& sub) {
    return (!sub.empty() && py_str_endswith(s, sub)) ? s.substr(0, s.size() - sub.size()) : s;
}
inline std::tuple<std::string, std::string, std::string> py_str_partition(const std::string& s, const std::string& sep) {
    if (sep.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("empty separator"));
    size_t i = s.find(sep);
    if (i == std::string::npos) return std::make_tuple(s, std::string(""), std::string(""));
    return std::make_tuple(s.substr(0, i), sep, s.substr(i + sep.size()));
}
inline std::tuple<std::string, std::string, std::string> py_str_rpartition(const std::string& s, const std::string& sep) {
    if (sep.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("empty separator"));
    size_t i = s.rfind(sep);
    if (i == std::string::npos) return std::make_tuple(std::string(""), std::string(""), s);
    return std::make_tuple(s.substr(0, i), sep, s.substr(i + sep.size()));
}

inline const std::string& py_require_ascii(const std::string& s) {
    if (!py_is_ascii(s)) py_trap("this text method on text that is not ASCII");
    return s;
}
inline std::string py_str_upper(const std::string& s) {
    py_require_ascii(s);
    std::string out = s;
    for (char& c : out) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    return out;
}
inline std::string py_str_lower(const std::string& s) {
    py_require_ascii(s);
    std::string out = s;
    for (char& c : out) if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    return out;
}
inline std::string py_str_casefold(const std::string& s) { return py_str_lower(s); }
inline std::string py_str_swapcase(const std::string& s) {
    py_require_ascii(s);
    std::string out = s;
    for (char& c : out) {
        if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
        else if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}
inline std::string py_str_capitalize(const std::string& s) {
    py_require_ascii(s);
    if (s.empty()) return "";
    std::string out = s;
    if (out[0] >= 'a' && out[0] <= 'z') out[0] = static_cast<char>(out[0] - 'a' + 'A');
    for (size_t i = 1; i < out.size(); ++i) if (out[i] >= 'A' && out[i] <= 'Z') out[i] = static_cast<char>(out[i] - 'A' + 'a');
    return out;
}
inline std::string py_str_title(const std::string& s) {
    py_require_ascii(s);
    std::string out = s;
    bool prev_alpha = false;
    for (char& c : out) {
        bool is_a = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
        if (is_a) {
            if (!prev_alpha && c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
            else if (prev_alpha && c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
        }
        prev_alpha = is_a;
    }
    return out;
}
inline bool py_str_isdigit(const std::string& s) {
    if (s.empty()) return false;
    if (!py_is_ascii(s)) py_trap("digits that are not ASCII");
    for (char c : s) if (c < '0' || c > '9') return false;
    return true;
}
inline bool py_str_isdecimal(const std::string& s) { return py_str_isdigit(s); }
inline bool py_str_isnumeric(const std::string& s) { return py_str_isdigit(s); }
inline bool py_str_isalpha(const std::string& s) {
    if (s.empty()) return false;
    py_require_ascii(s);
    for (char c : s) if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'))) return false;
    return true;
}
inline bool py_str_isalnum(const std::string& s) {
    if (s.empty()) return false;
    py_require_ascii(s);
    for (char c : s) if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) return false;
    return true;
}
inline bool py_str_isspace(const std::string& s) {
    if (s.empty()) return false;
    auto cps = py_utf8_decode(s);
    for (char32_t c : cps) if (!py_is_space_cp(c)) return false;
    return true;
}
inline bool py_str_isupper(const std::string& s) {
    py_require_ascii(s);
    bool seen = false;
    for (char c : s) {
        if (c >= 'a' && c <= 'z') return false;
        if (c >= 'A' && c <= 'Z') seen = true;
    }
    return seen;
}
inline bool py_str_islower(const std::string& s) {
    py_require_ascii(s);
    bool seen = false;
    for (char c : s) {
        if (c >= 'A' && c <= 'Z') return false;
        if (c >= 'a' && c <= 'z') seen = true;
    }
    return seen;
}

inline std::pair<int64_t, std::string> py_str_pad_info(const std::string& s, int64_t width, const std::string& fill) {
    if (py_utf8_len(fill) != 1) {
        throw std::static_pointer_cast<BaseException>(TypeError::create("The fill character must be exactly one character long"));
    }
    return {std::max<int64_t>(0, width - py_len(s)), fill};
}
inline std::string py_str_ljust(const std::string& s, int64_t width, const std::string& fill = " ") {
    auto [n, c] = py_str_pad_info(s, width, fill);
    return s + py_str_repeat(c, n);
}
inline std::string py_str_rjust(const std::string& s, int64_t width, const std::string& fill = " ") {
    auto [n, c] = py_str_pad_info(s, width, fill);
    return py_str_repeat(c, n) + s;
}
inline std::string py_str_center(const std::string& s, int64_t width, const std::string& fill = " ") {
    auto [n, c] = py_str_pad_info(s, width, fill);
    int64_t left = n / 2 + (n & width & 1);
    return py_str_repeat(c, left) + s + py_str_repeat(c, n - left);
}
inline std::string py_str_zfill(const std::string& s, int64_t width) {
    int64_t n = std::max<int64_t>(0, width - py_len(s));
    if (!s.empty() && (s[0] == '+' || s[0] == '-')) {
        return std::string(1, s[0]) + std::string(static_cast<size_t>(n), '0') + s.substr(1);
    }
    return std::string(static_cast<size_t>(n), '0') + s;
}
inline std::string py_str_expandtabs(const std::string& s, int64_t size = 8) {
    auto cps = py_utf8_decode(s);
    std::string out;
    int64_t at = 0;
    for (char32_t c : cps) {
        if (c == '\t') {
            int64_t n = size > 0 ? size - (at % size) : 0;
            out.append(static_cast<size_t>(n), ' ');
            at += n;
        } else {
            py_utf8_push(out, c);
            at = (c == '\n' || c == '\r') ? 0 : at + 1;
        }
    }
    return out;
}
inline PyBytes py_str_encode_utf8(const std::string& s) {
    return PyBytes(std::vector<uint8_t>(s.begin(), s.end()));
}
inline PyBytes py_str_encode_ascii(const std::string& s) {
    for (unsigned char c : s) if (c >= 128) py_trap("text that ascii cannot hold");
    return PyBytes(std::vector<uint8_t>(s.begin(), s.end()));
}
inline PyBytes py_str_encode_latin1(const std::string& s) {
    auto cps = py_utf8_decode(s);
    std::vector<uint8_t> out;
    out.reserve(cps.size());
    for (char32_t c : cps) {
        if (c >= 256) py_trap("text that latin-1 cannot hold");
        out.push_back(static_cast<uint8_t>(c));
    }
    return PyBytes(std::move(out));
}

// ---- int/float parsing & base formatting -----------------------------------

inline std::string py_uint_to_base(uint64_t n, int base, bool upper = false) {
    static constexpr char LOW[] = "0123456789abcdef";
    static constexpr char UPP[] = "0123456789ABCDEF";
    if (n == 0) return "0";
    const char* tbl = upper ? UPP : LOW;
    std::string out;
    while (n > 0) { out.push_back(tbl[n % static_cast<uint64_t>(base)]); n /= static_cast<uint64_t>(base); }
    std::reverse(out.begin(), out.end());
    return out;
}
inline uint64_t py_abs_u64(int64_t n) {
    return n < 0 ? (~static_cast<uint64_t>(n) + 1u) : static_cast<uint64_t>(n);
}
inline std::string py_bin(int64_t n) { return (n < 0 ? "-0b" : "0b") + py_uint_to_base(py_abs_u64(n), 2); }
inline std::string py_hex(int64_t n) { return (n < 0 ? "-0x" : "0x") + py_uint_to_base(py_abs_u64(n), 16); }
inline std::string py_oct(int64_t n) { return (n < 0 ? "-0o" : "0o") + py_uint_to_base(py_abs_u64(n), 8); }

inline int64_t py_str_to_int(const std::string& s, int64_t base = 10) {
    auto wrong = [&]() -> std::shared_ptr<BaseException> {
        return ValueError::create("invalid literal for int() with base " + std::to_string(base) + ": " + py_repr(s));
    };
    if (base != 0 && (base < 2 || base > 36)) {
        throw std::static_pointer_cast<BaseException>(ValueError::create("int() base must be >= 2 and <= 36, or 0"));
    }
    std::string text = py_str_strip(s);
    if (!py_is_ascii(text)) py_trap("digits that are not ASCII");
    for (char& c : text) if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    bool neg = false;
    if (!text.empty() && (text[0] == '+' || text[0] == '-')) { neg = (text[0] == '-'); text.erase(0, 1); }
    int64_t b = base;
    if (text.size() >= 2 && text[0] == '0') {
        int64_t mark = text[1] == 'x' ? 16 : text[1] == 'o' ? 8 : text[1] == 'b' ? 2 : 0;
        if (mark && (b == mark || b == 0)) {
            b = mark;
            text.erase(0, 2);
            if (!text.empty() && text[0] == '_') text.erase(0, 1);
        } else if (b == 0) {
            b = 10;
            size_t k = 0;
            while (k < text.size() && (text[k] == '0' || text[k] == '_')) ++k;
            if (k < text.size() && text[k] >= '1' && text[k] <= '9') throw wrong();
        }
    } else if (b == 0) {
        b = 10;
    }
    if (text.empty() || text.front() == '_' || text.back() == '_') throw wrong();
    bool prev_us = false;
    uint64_t acc = 0;
    uint64_t limit = neg ? (uint64_t(1) << 63) : static_cast<uint64_t>(std::numeric_limits<int64_t>::max());
    for (char c : text) {
        if (c == '_') {
            if (prev_us) throw wrong();
            prev_us = true;
            continue;
        }
        prev_us = false;
        int64_t d = -1;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'z') d = c - 'a' + 10;
        if (d < 0 || d >= b) throw wrong();
        uint64_t ub = static_cast<uint64_t>(b);
        uint64_t ud = static_cast<uint64_t>(d);
        if (acc > (limit - ud) / ub) py_trap("integer overflow");
        acc = acc * ub + ud;
    }
    if (neg) {
        if (acc == (uint64_t(1) << 63)) return std::numeric_limits<int64_t>::min();
        return -static_cast<int64_t>(acc);
    }
    return static_cast<int64_t>(acc);
}

inline double py_str_to_float(const std::string& s) {
    std::string text = py_str_strip(s);
    if (!py_is_ascii(text)) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
    std::string low = text;
    for (char& c : low) if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    double sign = 1.0;
    std::string word = low;
    if (!word.empty() && (word[0] == '+' || word[0] == '-')) { sign = (word[0] == '-') ? -1.0 : 1.0; word.erase(0, 1); }
    if (word == "inf" || word == "infinity") return sign * std::numeric_limits<double>::infinity();
    if (word == "nan") return std::copysign(std::numeric_limits<double>::quiet_NaN(), sign);
    std::string clean;
    for (size_t i = 0; i < word.size(); ++i) {
        char c = word[i];
        if (c == '_') {
            if (i == 0 || i + 1 == word.size()) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
            if (!std::isdigit(static_cast<unsigned char>(word[i - 1])) || !std::isdigit(static_cast<unsigned char>(word[i + 1]))) {
                throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
            }
            continue;
        }
        clean.push_back(c);
    }
    if (clean.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
    // Validate basic syntax
    size_t p = 0;
    bool has_digit = false;
    while (p < clean.size() && std::isdigit(static_cast<unsigned char>(clean[p]))) { has_digit = true; ++p; }
    if (p < clean.size() && clean[p] == '.') {
        ++p;
        while (p < clean.size() && std::isdigit(static_cast<unsigned char>(clean[p]))) { has_digit = true; ++p; }
    }
    if (!has_digit) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
    if (p < clean.size() && clean[p] == 'e') {
        ++p;
        if (p < clean.size() && (clean[p] == '+' || clean[p] == '-')) ++p;
        bool has_exp = false;
        while (p < clean.size() && std::isdigit(static_cast<unsigned char>(clean[p]))) { has_exp = true; ++p; }
        if (!has_exp) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
    }
    if (p != clean.size()) throw std::static_pointer_cast<BaseException>(ValueError::create("could not convert string to float: " + py_repr(s)));
    double val = std::strtod(clean.c_str(), nullptr);
    return sign < 0 ? -val : val;
}

// ---- py_format -------------------------------------------------------------

inline std::string py_group_digits(const std::string& digits, char mark, size_t every) {
    if (digits.size() <= every) return digits;
    std::string out;
    size_t rem = digits.size() % every;
    size_t pos = 0;
    if (rem > 0) { out.append(digits, 0, rem); pos = rem; }
    while (pos < digits.size()) {
        if (!out.empty()) out.push_back(mark);
        out.append(digits, pos, every);
        pos += every;
    }
    return out;
}

struct PyFormatSpec {
    std::string fill = " ";
    char align = 0;
    char sign = '-';
    bool sharp = false;
    bool zero = false;
    int64_t width = 0;
    char group = 0;
    int precision = -1;
    char kind = 0;
};

inline PyFormatSpec py_parse_format_spec(const std::string& spec) {
    PyFormatSpec fs;
    auto cps = py_utf8_decode(spec);
    size_t i = 0, n = cps.size();
    auto is_align = [](char32_t c) { return c == '<' || c == '>' || c == '=' || c == '^'; };
    if (n >= 2 && is_align(cps[1])) {
        fs.fill.clear();
        py_utf8_push(fs.fill, cps[0]);
        fs.align = static_cast<char>(cps[1]);
        i = 2;
    } else if (n >= 1 && is_align(cps[0])) {
        fs.align = static_cast<char>(cps[0]);
        i = 1;
    }
    if (i < n && (cps[i] == '-' || cps[i] == '+' || cps[i] == ' ')) { fs.sign = static_cast<char>(cps[i++]); }
    if (i < n && cps[i] == '#') { fs.sharp = true; ++i; }
    if (i < n && cps[i] == '0') { fs.zero = true; ++i; }
    while (i < n && cps[i] >= '0' && cps[i] <= '9') { fs.width = fs.width * 10 + static_cast<int64_t>(cps[i++] - '0'); }
    if (i < n && (cps[i] == ',' || cps[i] == '_')) { fs.group = static_cast<char>(cps[i++]); }
    if (i < n && cps[i] == '.') {
        ++i;
        if (i >= n || cps[i] < '0' || cps[i] > '9') py_trap("format " + spec);
        fs.precision = 0;
        while (i < n && cps[i] >= '0' && cps[i] <= '9') { fs.precision = fs.precision * 10 + static_cast<int>(cps[i++] - '0'); }
    }
    if (i < n && ((cps[i] >= 'a' && cps[i] <= 'z') || (cps[i] >= 'A' && cps[i] <= 'Z') || cps[i] == '%')) {
        fs.kind = static_cast<char>(cps[i++]);
    }
    if (i != n) py_trap("format " + spec);
    return fs;
}

inline std::string py_format_apply_align(const std::string& prefix, const std::string& text, const PyFormatSpec& fs) {
    int64_t room = fs.width - static_cast<int64_t>(py_utf8_len(prefix)) - static_cast<int64_t>(py_utf8_len(text));
    if (room <= 0) return prefix + text;
    if (fs.align == '=') return prefix + py_str_repeat(fs.fill, room) + text;
    if (fs.align == '<') return prefix + text + py_str_repeat(fs.fill, room);
    if (fs.align == '>') return py_str_repeat(fs.fill, room) + prefix + text;
    int64_t left = room / 2;
    return py_str_repeat(fs.fill, left) + prefix + text + py_str_repeat(fs.fill, room - left);
}

inline std::string py_format_str(const std::string& value, const std::string& spec) {
    if (spec.empty()) return value;
    auto fs = py_parse_format_spec(spec);
    if ((fs.kind && fs.kind != 's') || fs.sign != '-' || fs.group || fs.align == '=') {
        throw std::static_pointer_cast<BaseException>(ValueError::create(std::string("Unknown format code '") + (fs.kind ? std::string(1, fs.kind) : "") + "' for object of type 'str'"));
    }
    std::string text = value;
    if (fs.precision >= 0) {
        auto cps = py_utf8_decode(value);
        if (static_cast<size_t>(fs.precision) < cps.size()) text = py_utf8_encode(cps, 0, static_cast<size_t>(fs.precision));
    }
    if (fs.zero && fs.fill == " " && fs.align == 0) fs.fill = "0";
    if (!fs.align) fs.align = '<';
    return py_format_apply_align("", text, fs);
}

inline std::string py_format_int(int64_t value, const std::string& spec) {
    if (spec.empty()) return std::to_string(value);
    auto fs = py_parse_format_spec(spec);
    if (fs.kind == 'e' || fs.kind == 'E' || fs.kind == 'f' || fs.kind == 'F' || fs.kind == 'g' || fs.kind == 'G' || fs.kind == '%') {
        // Defer to float formatting
        double x = static_cast<double>(value);
        bool neg = std::signbit(x);
        double ax = std::fabs(x);
        std::string text;
        if (fs.kind == 'f' || fs.kind == 'F') text = py_fixed(ax, fs.precision < 0 ? 6 : fs.precision);
        else if (fs.kind == '%') text = py_fixed(ax * 100.0, fs.precision < 0 ? 6 : fs.precision) + "%";
        else if (fs.kind == 'e' || fs.kind == 'E') text = py_scientific(ax, fs.precision < 0 ? 6 : fs.precision);
        else text = py_general(ax, fs.precision < 0 ? 6 : fs.precision, fs.sharp);
        if (fs.kind == 'E' || fs.kind == 'F' || fs.kind == 'G') for (char& c : text) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
        if (fs.group) {
            size_t at = text.find_first_of(".eE%");
            if (at == std::string::npos) at = text.size();
            text = py_group_digits(text.substr(0, at), fs.group, 3) + text.substr(at);
        }
        std::string prefix = neg ? "-" : (fs.sign == '-' ? "" : std::string(1, fs.sign));
        if (fs.zero && !fs.align) { fs.align = '='; if (fs.fill == " ") fs.fill = "0"; }
        if (!fs.align) fs.align = '>';
        return py_format_apply_align(prefix, text, fs);
    }
    if (fs.precision >= 0) throw std::static_pointer_cast<BaseException>(ValueError::create("Precision not allowed in integer format specifier"));
    bool neg = value < 0;
    uint64_t n = py_abs_u64(value);
    std::string text, prefix;
    if (fs.kind == 'c') {
        text = py_chr(value);
        if (!fs.align) fs.align = '<';
        neg = false;
        fs.sign = '-';
    } else {
        int base = (fs.kind == 0 || fs.kind == 'd' || fs.kind == 'n') ? 10 : (fs.kind == 'x' || fs.kind == 'X') ? 16 : fs.kind == 'b' ? 2 : fs.kind == 'o' ? 8 : 0;
        if (!base) throw std::static_pointer_cast<BaseException>(ValueError::create(std::string("Unknown format code '") + fs.kind + "' for object of type 'int'"));
        text = py_uint_to_base(n, base, fs.kind == 'X');
        if (fs.group) text = py_group_digits(text, fs.group, base == 10 ? 3 : 4);
        if (fs.sharp && base != 10) prefix = std::string("0") + fs.kind;
    }
    prefix = (neg ? "-" : (fs.sign == '-' ? "" : std::string(1, fs.sign))) + prefix;
    if (fs.zero && !fs.align) { fs.align = '='; if (fs.fill == " ") fs.fill = "0"; }
    if (!fs.align) fs.align = '>';
    if (fs.align == '=' && fs.fill == "0" && fs.group && static_cast<int64_t>(prefix.size() + text.size()) < fs.width) {
        size_t every = (fs.kind == 'x' || fs.kind == 'X' || fs.kind == 'b' || fs.kind == 'o') ? 4 : 3;
        std::string whole;
        for (char c : text) if (c != ',' && c != '_') whole.push_back(c);
        while (static_cast<int64_t>(prefix.size() + py_group_digits(whole, fs.group, every).size()) < fs.width) whole.insert(0, "0");
        text = py_group_digits(whole, fs.group, every);
    }
    return py_format_apply_align(prefix, text, fs);
}

inline std::string py_format_float(double value, const std::string& spec) {
    if (spec.empty()) return py_float_repr(value);
    auto fs = py_parse_format_spec(spec);
    if (fs.kind && fs.kind != 'e' && fs.kind != 'E' && fs.kind != 'f' && fs.kind != 'F' &&
        fs.kind != 'g' && fs.kind != 'G' && fs.kind != 'n' && fs.kind != '%') {
        throw std::static_pointer_cast<BaseException>(ValueError::create(std::string("Unknown format code '") + fs.kind + "' for object of type 'float'"));
    }
    bool neg = std::signbit(value);
    double x = std::fabs(value);
    std::string text;
    if (!std::isfinite(x)) {
        text = std::string(std::isnan(x) ? "nan" : "inf") + (fs.kind == '%' ? "%" : "");
    } else if (fs.kind == 'f' || fs.kind == 'F') {
        text = py_fixed(x, fs.precision < 0 ? 6 : fs.precision);
    } else if (fs.kind == '%') {
        text = py_fixed(x * 100.0, fs.precision < 0 ? 6 : fs.precision) + "%";
    } else if (fs.kind == 'e' || fs.kind == 'E') {
        text = py_scientific(x, fs.precision < 0 ? 6 : fs.precision);
    } else if (fs.kind) {
        text = py_general(x, fs.precision < 0 ? 6 : fs.precision, fs.sharp);
    } else if (fs.precision < 0) {
        text = py_float_repr(x);
    } else {
        text = py_general(x, fs.precision, false);
        if (text.find('.') == std::string::npos && text.find('e') == std::string::npos) text += ".0";
    }
    if (fs.kind == 'E' || fs.kind == 'F' || fs.kind == 'G') for (char& c : text) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    if (fs.group) {
        size_t at = text.find_first_of(".eE%");
        if (at == std::string::npos) at = text.size();
        text = py_group_digits(text.substr(0, at), fs.group, 3) + text.substr(at);
    }
    std::string prefix = neg ? "-" : (fs.sign == '-' ? "" : std::string(1, fs.sign));
    if (fs.zero && !fs.align) { fs.align = '='; if (fs.fill == " ") fs.fill = "0"; }
    if (!fs.align) fs.align = '>';
    return py_format_apply_align(prefix, text, fs);
}

inline std::string py_format(const std::string& value, const std::string& spec) { return py_format_str(value, spec); }
inline std::string py_format(int64_t value, const std::string& spec) { return py_format_int(value, spec); }
inline std::string py_format(double value, const std::string& spec) { return py_format_float(value, spec); }
inline std::string py_format(bool value, const std::string& spec) {
    if (spec.empty()) return value ? "True" : "False";
    return py_format_int(value ? 1 : 0, spec);
}
inline std::string py_format(const PyNum& value, const std::string& spec) {
    return value.is_int() ? py_format_int(std::get<int64_t>(value.v), spec) : py_format_float(std::get<double>(value.v), spec);
}
template <typename T>
inline std::string py_format(const T& value, const std::string& spec) {
    return py_format_str(py_str(value), spec);
}

// ---- math module -----------------------------------------------------------

inline double py_math_domain(double x, bool bad) {
    if (bad) throw std::static_pointer_cast<BaseException>(ValueError::create("math domain error"));
    return x;
}
inline double py_math_sqrt(double x) { return py_math_domain(std::sqrt(x), x < 0.0); }
inline double py_math_exp(double x) {
    double r = std::exp(x);
    if (std::isinf(r) && std::isfinite(x)) throw std::static_pointer_cast<BaseException>(OverflowError::create("math range error"));
    return r;
}
inline double py_math_log(double x) { return py_math_domain(std::log(x), x <= 0.0); }
inline double py_math_log(double x, double base) {
    py_math_domain(0.0, x <= 0.0 || base <= 0.0);
    return py_float_truediv(std::log(x), std::log(base));
}
inline double py_math_log2(double x) { return py_math_domain(std::log2(x), x <= 0.0); }
inline double py_math_log10(double x) { return py_math_domain(std::log10(x), x <= 0.0); }
inline double py_math_log1p(double x) { return py_math_domain(std::log1p(x), x <= -1.0); }
inline double py_math_expm1(double x) { return std::expm1(x); }
inline double py_math_sin(double x) { return py_math_domain(std::sin(x), std::isinf(x)); }
inline double py_math_cos(double x) { return py_math_domain(std::cos(x), std::isinf(x)); }
inline double py_math_tan(double x) { return py_math_domain(std::tan(x), std::isinf(x)); }
inline double py_math_asin(double x) { return py_math_domain(std::asin(x), std::fabs(x) > 1.0); }
inline double py_math_acos(double x) { return py_math_domain(std::acos(x), std::fabs(x) > 1.0); }
inline double py_math_atan(double x) { return std::atan(x); }
inline double py_math_sinh(double x) { return std::sinh(x); }
inline double py_math_cosh(double x) { return std::cosh(x); }
inline double py_math_tanh(double x) { return std::tanh(x); }
inline double py_math_degrees(double x) { return x * (180.0 / 3.14159265358979323846); }
inline double py_math_radians(double x) { return x * (3.14159265358979323846 / 180.0); }
inline double py_math_fabs(double x) { return std::fabs(x); }
inline double py_math_pow(double a, double b) {
    py_math_domain(0.0, (a == 0.0 && b < 0.0) || (a < 0.0 && std::isfinite(a) && std::isfinite(b) && std::trunc(b) != b));
    return a == 1.0 ? 1.0 : std::pow(a, b);
}
inline double py_math_atan2(double a, double b) { return std::atan2(a, b); }
inline double py_math_hypot(double a, double b) { return std::hypot(a, b); }
inline double py_math_fmod(double a, double b) { return py_math_domain(std::fmod(a, b), b == 0.0 || std::isinf(a)); }
inline double py_math_copysign(double a, double b) { return std::copysign(a, b); }
inline int64_t py_math_floor(double x) { return py_float_to_int(std::floor(x)); }
inline int64_t py_math_ceil(double x) { return py_float_to_int(std::ceil(x)); }
inline int64_t py_math_trunc(double x) { return py_float_to_int(x); }
inline int64_t py_math_isqrt(int64_t n) {
    if (n < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("isqrt() argument must be nonnegative"));
    if (n < 2) return n;
    uint64_t un = static_cast<uint64_t>(n);
    uint64_t x = un;
    uint64_t y = (x + 1u) >> 1;
    while (y < x) { x = y; y = (x + un / x) >> 1; }
    return static_cast<int64_t>(x);
}
inline int64_t py_math_gcd(int64_t a, int64_t b) {
    uint64_t x = py_abs_u64(a), y = py_abs_u64(b);
    while (y != 0) { uint64_t t = x % y; x = y; y = t; }
    if (x > static_cast<uint64_t>(std::numeric_limits<int64_t>::max())) py_trap("integer overflow");
    return static_cast<int64_t>(x);
}
inline int64_t py_math_lcm(int64_t a, int64_t b) {
    if (a == 0 || b == 0) return 0;
    int64_t g = py_math_gcd(a, b);
    return py_abs(py_int_mul(a / g, b));
}
inline int64_t py_math_factorial(int64_t n) {
    if (n < 0) throw std::static_pointer_cast<BaseException>(ValueError::create("factorial() not defined for negative values"));
    int64_t r = 1;
    for (int64_t i = 2; i <= n; ++i) r = py_int_mul(r, i);
    return r;
}
inline int64_t py_math_perm(int64_t n, int64_t k) {
    if (n < 0 || k < 0) throw std::static_pointer_cast<BaseException>(ValueError::create(std::string(n < 0 ? "n" : "k") + " must be a non-negative integer"));
    if (k > n) return 0;
    int64_t r = 1;
    for (int64_t i = 0; i < k; ++i) r = py_int_mul(r, n - i);
    return r;
}
inline int64_t py_math_comb(int64_t n, int64_t k) {
    if (n < 0 || k < 0) throw std::static_pointer_cast<BaseException>(ValueError::create(std::string(n < 0 ? "n" : "k") + " must be a non-negative integer"));
    if (k > n) return 0;
    int64_t kk = std::min(k, n - k);
    int64_t r = 1;
    for (int64_t i = 1; i <= kk; ++i) {
        int64_t num = n - kk + i;
        int64_t g = py_math_gcd(num, i);
        r = py_int_mul(r / (i / g), num / g);
    }
    return r;
}
inline bool py_math_isnan(double x) { return std::isnan(x); }
inline bool py_math_isinf(double x) { return std::isinf(x); }
inline bool py_math_isfinite(double x) { return std::isfinite(x); }
inline bool py_math_isclose(double a, double b) {
    return a == b || (std::isfinite(a) && std::isfinite(b) && std::fabs(a - b) <= 1e-9 * std::max(std::fabs(a), std::fabs(b)));
}

// ---- enum lookup -----------------------------------------------------------

template <typename E>
inline std::shared_ptr<E> py_enum_by_value(const std::vector<std::shared_ptr<E>>& members, const decltype(std::declval<E>().value)& val, const std::string& name) {
    for (const auto& m : members) if (py_eq(m->value, val)) return m;
    throw std::static_pointer_cast<BaseException>(ValueError::create(py_repr(val) + " is not a valid " + name));
}
template <typename E>
inline std::shared_ptr<E> py_enum_by_name(const std::vector<std::shared_ptr<E>>& members, const std::string& key, const std::string&) {
    for (const auto& m : members) if (m->name == key) return m;
    throw std::static_pointer_cast<BaseException>(KeyError::create(py_repr(key)));
}

// ---- I/O & entrypoint ------------------------------------------------------

inline std::string py_out_buf;

inline void py_flush() {
    if (!py_out_buf.empty()) {
        std::cout.write(py_out_buf.data(), static_cast<std::streamsize>(py_out_buf.size()));
        py_out_buf.clear();
    }
    std::cout.flush();
}

inline void py_put(const std::string& text) {
    py_out_buf += text;
    if (py_out_buf.size() > 65536) py_flush();
}

inline void py_print(std::initializer_list<std::string> parts) {
    size_t i = 0;
    for (const auto& p : parts) {
        if (i++) py_out_buf.push_back(' ');
        py_out_buf += p;
    }
    py_out_buf.push_back('\n');
    if (py_out_buf.size() > 65536) py_flush();
}

inline void py_print_with(const std::vector<std::string>& parts, const std::string& sep, const std::string& end, bool error) {
    std::string text;
    for (size_t i = 0; i < parts.size(); ++i) {
        if (i) text += sep;
        text += parts[i];
    }
    text += end;
    if (error) { std::cerr.write(text.data(), static_cast<std::streamsize>(text.size())); std::cerr.flush(); }
    else py_put(text);
}

template <typename T>
inline void py_print_all(PyIter<T> items, const std::string& sep, const std::string& end, bool error) {
    std::vector<std::string> parts;
    while (auto x = items.next_opt()) parts.push_back(py_str(*x));
    py_print_with(parts, sep, end, error);
}

inline int64_t py_write(const std::string& text, bool error) {
    if (error) { std::cerr.write(text.data(), static_cast<std::streamsize>(text.size())); std::cerr.flush(); }
    else py_put(text);
    return static_cast<int64_t>(py_utf8_len(text));
}

inline std::vector<std::string> py_argv_vec;
inline PyList<std::string> py_argv() { return std::make_shared<std::vector<std::string>>(py_argv_vec); }

inline std::string py_input(const std::string& prompt = "") {
    py_put(prompt);
    py_flush();
    std::string line;
    if (!std::getline(std::cin, line)) {
        throw std::static_pointer_cast<BaseException>(EOFError::create("EOF when reading a line"));
    }
    if (!line.empty() && line.back() == '\r') line.pop_back();
    return line;
}

template <typename Fn>
inline int py_run(Fn&& main_fn) {
    int code = 0;
    try {
        main_fn();
    } catch (const PyTrap& t) {
        py_flush();
        std::cerr << "migrated program stopped: " << t.why << "\n";
        std::cerr.flush();
        return 70;
    } catch (const std::shared_ptr<BaseException>& e) {
        py_flush();
        if (auto sx = std::dynamic_pointer_cast<SystemExit>(e)) {
            code = static_cast<int>(sx->code);
            if (!sx->msg.empty()) std::cerr << sx->msg << "\n";
        } else {
            std::string text = e->str_();
            std::cerr << "Traceback (most recent call last):\n" << e->py_type_name_()
                      << (text.empty() ? "" : ": " + text) << "\n";
            code = 1;
        }
        std::cerr.flush();
    }
    py_flush();
    return code;
}

// ---- re (deterministic backtracking engine) & json.loads ----

struct PyMatch {
    std::vector<std::optional<std::string>> groups_;
    std::vector<int64_t> starts_;
    std::vector<int64_t> ends_;
    std::vector<std::pair<std::string, size_t>> names_;

    size_t find_name(const std::string& name) const {
        for (const auto& kv : names_) if (kv.first == name) return kv.second;
        throw std::static_pointer_cast<BaseException>(IndexError::create("no such group"));
    }
    std::string group(int64_t idx = 0) const {
        if (idx < 0 || static_cast<size_t>(idx) >= groups_.size())
            throw std::static_pointer_cast<BaseException>(IndexError::create("no such group"));
        return groups_[static_cast<size_t>(idx)].value_or("");
    }
    std::optional<std::string> group_opt(int64_t idx = 0) const {
        if (idx < 0 || static_cast<size_t>(idx) >= groups_.size())
            throw std::static_pointer_cast<BaseException>(IndexError::create("no such group"));
        return groups_[static_cast<size_t>(idx)];
    }
    std::string group_name(const std::string& name) const { return group(static_cast<int64_t>(find_name(name))); }
    std::optional<std::string> group_name_opt(const std::string& name) const { return group_opt(static_cast<int64_t>(find_name(name))); }
    PyVTuple<std::string> groups(const std::string& def = "") const {
        PyVTuple<std::string> out;
        auto vec = std::make_shared<std::vector<std::string>>();
        for (size_t i = 1; i < groups_.size(); ++i) vec->push_back(groups_[i].value_or(def));
        out.items = vec;
        return out;
    }
    PyDict<std::string, std::string> groupdict(const std::string& def = "") const {
        auto d = py_dict_empty<std::string, std::string>();
        for (const auto& kv : names_) {
            std::string val = kv.second < groups_.size() ? groups_[kv.second].value_or(def) : def;
            py_dict_set(d, kv.first, val);
        }
        return d;
    }
    int64_t start(int64_t idx = 0) const {
        if (idx < 0 || static_cast<size_t>(idx) >= starts_.size())
            throw std::static_pointer_cast<BaseException>(IndexError::create("no such group"));
        return starts_[static_cast<size_t>(idx)];
    }
    int64_t end(int64_t idx = 0) const {
        if (idx < 0 || static_cast<size_t>(idx) >= ends_.size())
            throw std::static_pointer_cast<BaseException>(IndexError::create("no such group"));
        return ends_[static_cast<size_t>(idx)];
    }
    std::tuple<int64_t, int64_t> span(int64_t idx = 0) const { return {start(idx), end(idx)}; }
};

struct PyReClassItem {
    enum Kind { Single, Range, Digit, NonDigit, Word, NonWord, Space, NonSpace } kind = Single;
    uint32_t a = 0, b = 0;
};

struct PyReNode {
    enum Kind { Lit, Dot, Start, End, StrStart, StrEnd, WordBound, Class, Group } kind = Lit;
    uint32_t ch = 0;
    bool negated = false;
    std::vector<PyReClassItem> items;
    size_t group_idx = std::numeric_limits<size_t>::max();
    std::vector<std::vector<PyReNode>> alts;
    size_t min_r = 1;
    bool has_max = true;
    size_t max_r = 1;
    bool lazy = false;
};

inline bool py_re_is_word(uint32_t c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_';
}
inline uint32_t py_re_lower(uint32_t c) { return (c >= 'A' && c <= 'Z') ? c + 32 : c; }
inline bool py_re_is_space(uint32_t c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v'; }
inline bool py_re_is_digit(uint32_t c) { return c >= '0' && c <= '9'; }

inline std::vector<uint32_t> py_re_utf8_to_cps(const std::string& s) {
    std::vector<uint32_t> cps;
    size_t i = 0;
    while (i < s.size()) {
        uint8_t b = static_cast<uint8_t>(s[i]);
        if (b < 0x80) { cps.push_back(b); ++i; }
        else if ((b & 0xE0) == 0xC0 && i + 1 < s.size()) {
            cps.push_back(((b & 0x1F) << 6) | (static_cast<uint8_t>(s[i+1]) & 0x3F)); i += 2;
        } else if ((b & 0xF0) == 0xE0 && i + 2 < s.size()) {
            cps.push_back(((b & 0x0F) << 12) | ((static_cast<uint8_t>(s[i+1]) & 0x3F) << 6) | (static_cast<uint8_t>(s[i+2]) & 0x3F)); i += 3;
        } else if ((b & 0xF8) == 0xF0 && i + 3 < s.size()) {
            cps.push_back(((b & 0x07) << 18) | ((static_cast<uint8_t>(s[i+1]) & 0x3F) << 12) | ((static_cast<uint8_t>(s[i+2]) & 0x3F) << 6) | (static_cast<uint8_t>(s[i+3]) & 0x3F)); i += 4;
        } else { cps.push_back(b); ++i; }
    }
    return cps;
}
inline std::string py_re_cps_to_utf8(const std::vector<uint32_t>& cps, size_t a, size_t b) {
    std::string out;
    for (size_t i = a; i < b; ++i) {
        uint32_t cp = cps[i];
        if (cp < 0x80) out.push_back(static_cast<char>(cp));
        else if (cp < 0x800) {
            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp < 0x10000) {
            out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else {
            out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        }
    }
    return out;
}

struct PyReParser {
    std::vector<uint32_t> cps;
    size_t pos = 0;
    size_t groups = 0;
    std::vector<std::pair<std::string, size_t>> names;

    bool has() const { return pos < cps.size(); }
    uint32_t peek() const { return cps[pos]; }
    uint32_t next() { return cps[pos++]; }

    std::vector<std::vector<PyReNode>> parse_alts(bool stop_paren) {
        std::vector<std::vector<PyReNode>> alts;
        for (;;) {
            alts.push_back(parse_seq(stop_paren));
            if (has() && peek() == '|') { ++pos; } else break;
        }
        if (stop_paren) {
            if (!has() || next() != ')') throw std::static_pointer_cast<BaseException>(ValueError::create("missing ')'"));
        } else if (has()) {
            throw std::static_pointer_cast<BaseException>(ValueError::create("unbalanced ')'"));
        }
        return alts;
    }
    std::vector<PyReNode> parse_seq(bool stop_paren) {
        std::vector<PyReNode> seq;
        while (has() && peek() != '|' && peek() != ')') {
            PyReNode node = parse_atom();
            parse_quant(node);
            seq.push_back(std::move(node));
        }
        (void)stop_paren;
        return seq;
    }
    PyReNode parse_atom() {
        uint32_t c = next();
        PyReNode n;
        if (c == '.') { n.kind = PyReNode::Dot; return n; }
        if (c == '^') { n.kind = PyReNode::Start; return n; }
        if (c == '$') { n.kind = PyReNode::End; return n; }
        if (c == '\\') {
            if (!has()) throw std::static_pointer_cast<BaseException>(ValueError::create("bad escape"));
            uint32_t e = next();
            if (e == 'd' || e == 'D' || e == 'w' || e == 'W' || e == 's' || e == 'S') {
                n.kind = PyReNode::Class;
                PyReClassItem it;
                it.kind = e == 'd' ? PyReClassItem::Digit : e == 'D' ? PyReClassItem::NonDigit
                        : e == 'w' ? PyReClassItem::Word : e == 'W' ? PyReClassItem::NonWord
                        : e == 's' ? PyReClassItem::Space : PyReClassItem::NonSpace;
                n.items.push_back(it);
                return n;
            }
            if (e == 'A') { n.kind = PyReNode::StrStart; return n; }
            if (e == 'Z') { n.kind = PyReNode::StrEnd; return n; }
            if (e == 'b' || e == 'B') { n.kind = PyReNode::WordBound; n.negated = (e == 'B'); return n; }
            n.kind = PyReNode::Lit;
            n.ch = e == 'n' ? '\n' : e == 'r' ? '\r' : e == 't' ? '\t' : e == 'f' ? '\f' : e == 'v' ? '\v' : e;
            return n;
        }
        if (c == '[') {
            n.kind = PyReNode::Class;
            if (has() && peek() == '^') { n.negated = true; ++pos; }
            bool first = true;
            while (has()) {
                if (peek() == ']' && !first) { ++pos; return n; }
                first = false;
                auto item = parse_class_item();
                if (item.kind == PyReClassItem::Single && has() && peek() == '-' && pos + 1 < cps.size() && cps[pos + 1] != ']') {
                    ++pos;
                    auto hi = parse_class_item();
                    if (hi.kind == PyReClassItem::Single) {
                        n.items.push_back({PyReClassItem::Range, item.a, hi.a});
                    } else {
                        n.items.push_back(item);
                        n.items.push_back({PyReClassItem::Single, '-', 0});
                        n.items.push_back(hi);
                    }
                } else {
                    n.items.push_back(item);
                }
            }
            throw std::static_pointer_cast<BaseException>(ValueError::create("unterminated character set"));
        }
        if (c == '(') {
            n.kind = PyReNode::Group;
            if (has() && peek() == '?') {
                ++pos;
                if (!has()) throw std::static_pointer_cast<BaseException>(ValueError::create("unexpected end"));
                uint32_t q = next();
                if (q == ':') {
                    n.group_idx = std::numeric_limits<size_t>::max();
                    n.alts = parse_alts(true);
                    return n;
                }
                if (q == 'P' && has() && next() == '<') {
                    std::string gname;
                    while (has()) {
                        uint32_t gc = next();
                        if (gc == '>') break;
                        gname.push_back(static_cast<char>(gc));
                    }
                    if (gname.empty()) throw std::static_pointer_cast<BaseException>(ValueError::create("missing group name"));
                    ++groups;
                    n.group_idx = groups;
                    names.emplace_back(gname, groups);
                    n.alts = parse_alts(true);
                    return n;
                }
                throw std::static_pointer_cast<BaseException>(ValueError::create("unsupported group syntax"));
            }
            ++groups;
            n.group_idx = groups;
            n.alts = parse_alts(true);
            return n;
        }
        if (c == '*' || c == '+' || c == '?') throw std::static_pointer_cast<BaseException>(ValueError::create("nothing to repeat"));
        n.kind = PyReNode::Lit;
        n.ch = c;
        return n;
    }
    PyReClassItem parse_class_item() {
        uint32_t c = next();
        if (c == '\\') {
            if (!has()) throw std::static_pointer_cast<BaseException>(ValueError::create("bad escape"));
            uint32_t e = next();
            if (e == 'd') return {PyReClassItem::Digit, 0, 0};
            if (e == 'D') return {PyReClassItem::NonDigit, 0, 0};
            if (e == 'w') return {PyReClassItem::Word, 0, 0};
            if (e == 'W') return {PyReClassItem::NonWord, 0, 0};
            if (e == 's') return {PyReClassItem::Space, 0, 0};
            if (e == 'S') return {PyReClassItem::NonSpace, 0, 0};
            if (e == 'n') return {PyReClassItem::Single, '\n', 0};
            if (e == 'r') return {PyReClassItem::Single, '\r', 0};
            if (e == 't') return {PyReClassItem::Single, '\t', 0};
            return {PyReClassItem::Single, e, 0};
        }
        return {PyReClassItem::Single, c, 0};
    }
    void parse_quant(PyReNode& n) {
        if (!has()) return;
        uint32_t c = peek();
        if (c == '*') { ++pos; n.min_r = 0; n.has_max = false; }
        else if (c == '+') { ++pos; n.min_r = 1; n.has_max = false; }
        else if (c == '?') { ++pos; n.min_r = 0; n.has_max = true; n.max_r = 1; }
        else if (c == '{') {
            size_t save = pos++;
            std::string lo_s;
            while (has() && py_re_is_digit(peek())) lo_s.push_back(static_cast<char>(next()));
            if (lo_s.empty()) { pos = save; return; }
            size_t lo = static_cast<size_t>(std::stoul(lo_s));
            if (has() && peek() == '}') { ++pos; n.min_r = lo; n.has_max = true; n.max_r = lo; }
            else if (has() && peek() == ',') {
                ++pos;
                std::string hi_s;
                while (has() && py_re_is_digit(peek())) hi_s.push_back(static_cast<char>(next()));
                if (has() && peek() == '}') {
                    ++pos; n.min_r = lo;
                    if (hi_s.empty()) { n.has_max = false; }
                    else { n.has_max = true; n.max_r = static_cast<size_t>(std::stoul(hi_s)); }
                } else { pos = save; return; }
            } else { pos = save; return; }
        } else return;
        if (has() && peek() == '?') { ++pos; n.lazy = true; }
    }
};

struct PyReState {
    std::vector<int64_t> starts;
    std::vector<int64_t> ends;
};

struct PyReEngine {
    const std::vector<uint32_t>& cps;
    int64_t flags;
    size_t steps = 0;
    size_t limit = 200000;

    bool icase() const { return (flags & 2) != 0; }
    bool multiline() const { return (flags & 8) != 0; }
    bool dotall() const { return (flags & 16) != 0; }

    void tick() {
        if (++steps > limit) throw std::static_pointer_cast<BaseException>(RuntimeError::create("regex step limit exceeded"));
    }
    bool class_hit(const PyReClassItem& it, uint32_t c) const {
        switch (it.kind) {
            case PyReClassItem::Single: return icase() ? py_re_lower(it.a) == py_re_lower(c) : it.a == c;
            case PyReClassItem::Range:
                if (icase()) {
                    uint32_t lc = py_re_lower(c);
                    return (py_re_lower(it.a) <= lc && lc <= py_re_lower(it.b)) || (it.a <= c && c <= it.b);
                }
                return it.a <= c && c <= it.b;
            case PyReClassItem::Digit: return py_re_is_digit(c);
            case PyReClassItem::NonDigit: return !py_re_is_digit(c);
            case PyReClassItem::Word: return py_re_is_word(c);
            case PyReClassItem::NonWord: return !py_re_is_word(c);
            case PyReClassItem::Space: return py_re_is_space(c);
            case PyReClassItem::NonSpace: return !py_re_is_space(c);
        }
        return false;
    }
    std::vector<std::pair<size_t, PyReState>> match_atom(const PyReNode& n, size_t pos, const PyReState& st) {
        tick();
        if (n.kind == PyReNode::Lit) {
            if (pos < cps.size()) {
                uint32_t c = cps[pos];
                bool ok = icase() ? py_re_lower(n.ch) == py_re_lower(c) : n.ch == c;
                if (ok) return {{pos + 1, st}};
            }
            return {};
        }
        if (n.kind == PyReNode::Dot) {
            if (pos < cps.size() && (dotall() || cps[pos] != '\n')) return {{pos + 1, st}};
            return {};
        }
        if (n.kind == PyReNode::Start) {
            bool ok = pos == 0 || (multiline() && pos > 0 && cps[pos - 1] == '\n');
            return ok ? std::vector<std::pair<size_t, PyReState>>{{pos, st}} : std::vector<std::pair<size_t, PyReState>>{};
        }
        if (n.kind == PyReNode::End) {
            bool ok = pos == cps.size() || (multiline() && pos < cps.size() && cps[pos] == '\n');
            return ok ? std::vector<std::pair<size_t, PyReState>>{{pos, st}} : std::vector<std::pair<size_t, PyReState>>{};
        }
        if (n.kind == PyReNode::StrStart) return pos == 0 ? std::vector<std::pair<size_t, PyReState>>{{pos, st}} : std::vector<std::pair<size_t, PyReState>>{};
        if (n.kind == PyReNode::StrEnd) return pos == cps.size() ? std::vector<std::pair<size_t, PyReState>>{{pos, st}} : std::vector<std::pair<size_t, PyReState>>{};
        if (n.kind == PyReNode::WordBound) {
            bool prev = pos > 0 && py_re_is_word(cps[pos - 1]);
            bool curr = pos < cps.size() && py_re_is_word(cps[pos]);
            return ((prev != curr) != n.negated) ? std::vector<std::pair<size_t, PyReState>>{{pos, st}} : std::vector<std::pair<size_t, PyReState>>{};
        }
        if (n.kind == PyReNode::Class) {
            if (pos < cps.size()) {
                bool hit = false;
                for (const auto& it : n.items) if (class_hit(it, cps[pos])) { hit = true; break; }
                if (hit != n.negated) return {{pos + 1, st}};
            }
            return {};
        }
        std::vector<std::pair<size_t, PyReState>> out;
        for (const auto& alt : n.alts) {
            PyReState sub = st;
            if (n.group_idx != std::numeric_limits<size_t>::max() && n.group_idx < sub.starts.size())
                sub.starts[n.group_idx] = static_cast<int64_t>(pos);
            for (auto& res : match_seq(alt, 0, pos, sub)) {
                if (n.group_idx != std::numeric_limits<size_t>::max() && n.group_idx < res.second.ends.size())
                    res.second.ends[n.group_idx] = static_cast<int64_t>(res.first);
                out.push_back(std::move(res));
            }
        }
        return out;
    }
    std::vector<std::pair<size_t, PyReState>> match_seq(const std::vector<PyReNode>& seq, size_t idx, size_t pos, const PyReState& st) {
        tick();
        if (idx >= seq.size()) return {{pos, st}};
        const auto& n = seq[idx];
        if (n.min_r == 1 && n.has_max && n.max_r == 1) {
            std::vector<std::pair<size_t, PyReState>> out;
            for (const auto& step : match_atom(n, pos, st)) {
                auto tail = match_seq(seq, idx + 1, step.first, step.second);
                out.insert(out.end(), tail.begin(), tail.end());
            }
            return out;
        }
        std::vector<std::pair<size_t, PyReState>> out;
        match_rep(seq, idx, pos, 0, st, out);
        return out;
    }
    void match_rep(const std::vector<PyReNode>& seq, size_t idx, size_t pos, size_t cnt, const PyReState& st, std::vector<std::pair<size_t, PyReState>>& out) {
        const auto& n = seq[idx];
        bool can_more = !n.has_max || cnt < n.max_r;
        bool can_stop = cnt >= n.min_r;
        if (n.lazy && can_stop) {
            auto tail = match_seq(seq, idx + 1, pos, st);
            out.insert(out.end(), tail.begin(), tail.end());
        }
        if (can_more) {
            for (const auto& step : match_atom(n, pos, st)) {
                if (step.first == pos && cnt >= n.min_r) continue;
                match_rep(seq, idx, step.first, cnt + 1, step.second, out);
            }
        }
        if (!n.lazy && can_stop) {
            auto tail = match_seq(seq, idx + 1, pos, st);
            out.insert(out.end(), tail.begin(), tail.end());
        }
    }
};

struct PyPattern {
    std::string pattern;
    int64_t flags = 0;
    std::vector<std::vector<PyReNode>> alts;
    size_t num_groups = 0;
    std::vector<std::pair<std::string, size_t>> names;

    std::optional<PyMatch> run_at(const std::vector<uint32_t>& cps, size_t start_pos, bool full) const {
        PyReEngine eng{cps, flags};
        PyReState init;
        init.starts.assign(num_groups + 1, -1);
        init.ends.assign(num_groups + 1, -1);
        init.starts[0] = static_cast<int64_t>(start_pos);
        for (const auto& alt : alts) {
            for (auto& res : eng.match_seq(alt, 0, start_pos, init)) {
                if (full && res.first != cps.size()) continue;
                res.second.ends[0] = static_cast<int64_t>(res.first);
                PyMatch m;
                m.starts_ = res.second.starts;
                m.ends_ = res.second.ends;
                m.names_ = names;
                m.groups_.resize(num_groups + 1);
                for (size_t g = 0; g <= num_groups; ++g) {
                    if (m.starts_[g] >= 0 && m.ends_[g] >= 0) {
                        m.groups_[g] = py_re_cps_to_utf8(cps, static_cast<size_t>(m.starts_[g]), static_cast<size_t>(m.ends_[g]));
                    }
                }
                return m;
            }
        }
        return std::nullopt;
    }
    std::optional<PyMatch> match(const std::string& s) const { return run_at(py_re_utf8_to_cps(s), 0, false); }
    std::optional<PyMatch> fullmatch(const std::string& s) const { return run_at(py_re_utf8_to_cps(s), 0, true); }
    std::optional<PyMatch> search(const std::string& s) const {
        auto cps = py_re_utf8_to_cps(s);
        for (size_t i = 0; i <= cps.size(); ++i) {
            auto m = run_at(cps, i, false);
            if (m.has_value()) return m;
        }
        return std::nullopt;
    }
    PyList<std::string> findall(const std::string& s) const {
        auto cps = py_re_utf8_to_cps(s);
        auto out = py_list_make<std::string>({});
        size_t pos = 0;
        while (pos <= cps.size()) {
            std::optional<PyMatch> found;
            for (size_t i = pos; i <= cps.size(); ++i) {
                found = run_at(cps, i, false);
                if (found.has_value()) break;
            }
            if (!found.has_value()) break;
            out->push_back(num_groups >= 1 ? found->groups_[1].value_or("") : found->groups_[0].value_or(""));
            size_t s0 = static_cast<size_t>(found->starts_[0]), e0 = static_cast<size_t>(found->ends_[0]);
            pos = (e0 == s0) ? e0 + 1 : e0;
        }
        return out;
    }
    std::string sub(const std::string& repl, const std::string& s, int64_t count = 0) const {
        auto cps = py_re_utf8_to_cps(s);
        std::string out;
        size_t pos = 0;
        int64_t done = 0;
        while (pos <= cps.size() && (count <= 0 || done < count)) {
            std::optional<PyMatch> found;
            for (size_t i = pos; i <= cps.size(); ++i) {
                found = run_at(cps, i, false);
                if (found.has_value()) break;
            }
            if (!found.has_value()) break;
            size_t s0 = static_cast<size_t>(found->starts_[0]), e0 = static_cast<size_t>(found->ends_[0]);
            out += py_re_cps_to_utf8(cps, pos, s0);
            out += repl;
            ++done;
            if (e0 == s0) {
                if (e0 < cps.size()) out += py_re_cps_to_utf8(cps, e0, e0 + 1);
                pos = e0 + 1;
            } else pos = e0;
        }
        if (pos < cps.size()) out += py_re_cps_to_utf8(cps, pos, cps.size());
        return out;
    }
    PyList<std::string> split(const std::string& s, int64_t maxsplit = 0) const {
        auto cps = py_re_utf8_to_cps(s);
        auto out = py_list_make<std::string>({});
        size_t pos = 0;
        int64_t done = 0;
        while (pos <= cps.size() && (maxsplit <= 0 || done < maxsplit)) {
            std::optional<PyMatch> found;
            for (size_t i = pos; i <= cps.size(); ++i) {
                found = run_at(cps, i, false);
                if (found.has_value()) break;
            }
            if (!found.has_value()) break;
            size_t s0 = static_cast<size_t>(found->starts_[0]), e0 = static_cast<size_t>(found->ends_[0]);
            out->push_back(py_re_cps_to_utf8(cps, pos, s0));
            ++done;
            pos = (e0 == s0) ? e0 + 1 : e0;
        }
        out->push_back(pos < cps.size() ? py_re_cps_to_utf8(cps, pos, cps.size()) : "");
        return out;
    }
};

inline std::string py_re_strip_verbose(const std::string& p) {
    std::string out;
    bool in_class = false;
    for (size_t i = 0; i < p.size(); ++i) {
        char c = p[i];
        if (c == '\\' && i + 1 < p.size()) { out.push_back(c); out.push_back(p[++i]); continue; }
        if (c == '[' && !in_class) { in_class = true; out.push_back(c); continue; }
        if (c == ']' && in_class) { in_class = false; out.push_back(c); continue; }
        if (!in_class) {
            if (c == '#') { while (i < p.size() && p[i] != '\n') ++i; continue; }
            if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v') continue;
        }
        out.push_back(c);
    }
    return out;
}

inline PyPattern py_re_compile(const std::string& pattern, int64_t flags = 0) {
    std::string cleaned = (flags & 64) ? py_re_strip_verbose(pattern) : pattern;
    PyReParser parser{py_re_utf8_to_cps(cleaned), 0, 0, {}};
    auto alts = parser.parse_alts(false);
    return PyPattern{pattern, flags, std::move(alts), parser.groups, std::move(parser.names)};
}
inline std::optional<PyMatch> py_re_match(const std::string& p, const std::string& s, int64_t f = 0) { return py_re_compile(p, f).match(s); }
inline std::optional<PyMatch> py_re_search(const std::string& p, const std::string& s, int64_t f = 0) { return py_re_compile(p, f).search(s); }
inline std::optional<PyMatch> py_re_fullmatch(const std::string& p, const std::string& s, int64_t f = 0) { return py_re_compile(p, f).fullmatch(s); }
inline PyList<std::string> py_re_findall(const std::string& p, const std::string& s, int64_t f = 0) { return py_re_compile(p, f).findall(s); }
inline std::string py_re_sub(const std::string& p, const std::string& r, const std::string& s, int64_t c = 0, int64_t f = 0) { return py_re_compile(p, f).sub(r, s, c); }
inline PyList<std::string> py_re_split(const std::string& p, const std::string& s, int64_t ms = 0, int64_t f = 0) { return py_re_compile(p, f).split(s, ms); }

struct PyJsonReader {
    const std::string& s;
    size_t pos = 0;
    void skip_ws() { while (pos < s.size() && (s[pos] == ' ' || s[pos] == '\t' || s[pos] == '\n' || s[pos] == '\r')) ++pos; }
    uint32_t read_hex4() {
        uint32_t v = 0;
        for (int i = 0; i < 4; ++i) {
            if (pos >= s.size()) throw std::static_pointer_cast<BaseException>(ValueError::create("short unicode escape"));
            char c = s[pos++];
            uint32_t d = (c >= '0' && c <= '9') ? (c - '0') : (c >= 'a' && c <= 'f') ? (10 + c - 'a') : (c >= 'A' && c <= 'F') ? (10 + c - 'A') : 99;
            if (d == 99) throw std::static_pointer_cast<BaseException>(ValueError::create("invalid hex digit"));
            v = (v << 4) | d;
        }
        return v;
    }
    std::string parse_str() {
        skip_ws();
        if (pos >= s.size() || s[pos] != '"') throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON string"));
        ++pos;
        std::string out;
        while (pos < s.size()) {
            char c = s[pos++];
            if (c == '"') return out;
            if (c == '\\') {
                if (pos >= s.size()) throw std::static_pointer_cast<BaseException>(ValueError::create("unterminated escape"));
                char e = s[pos++];
                if (e == '"' || e == '\\' || e == '/') out.push_back(e);
                else if (e == 'b') out.push_back('\b');
                else if (e == 'f') out.push_back('\f');
                else if (e == 'n') out.push_back('\n');
                else if (e == 'r') out.push_back('\r');
                else if (e == 't') out.push_back('\t');
                else if (e == 'u') {
                    uint32_t code = read_hex4();
                    if (code >= 0xD800 && code <= 0xDBFF) {
                        if (pos + 2 > s.size() || s[pos] != '\\' || s[pos + 1] != 'u')
                            throw std::static_pointer_cast<BaseException>(ValueError::create("unpaired surrogate"));
                        pos += 2;
                        uint32_t low = read_hex4();
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
                    }
                    out += py_re_cps_to_utf8({code}, 0, 1);
                } else throw std::static_pointer_cast<BaseException>(ValueError::create("invalid JSON escape"));
            } else out.push_back(c);
        }
        throw std::static_pointer_cast<BaseException>(ValueError::create("unterminated JSON string"));
    }
    int64_t parse_int() {
        skip_ws();
        size_t start = pos;
        if (pos < s.size() && s[pos] == '-') ++pos;
        while (pos < s.size() && s[pos] >= '0' && s[pos] <= '9') ++pos;
        if (pos == start) throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON integer"));
        return std::stoll(s.substr(start, pos - start));
    }
    void finish() {
        skip_ws();
        if (pos != s.size()) throw std::static_pointer_cast<BaseException>(ValueError::create("extra data after JSON value"));
    }
};
inline std::string py_json_loads_str(const std::string& s) { PyJsonReader r{s}; auto v = r.parse_str(); r.finish(); return v; }
inline PyList<std::string> py_json_loads_list_str(const std::string& s) {
    PyJsonReader r{s}; r.skip_ws();
    if (r.pos >= s.size() || s[r.pos++] != '[') throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON array"));
    auto out = py_list_make<std::string>({}); r.skip_ws();
    if (r.pos < s.size() && s[r.pos] == ']') { ++r.pos; r.finish(); return out; }
    for (;;) {
        out->push_back(r.parse_str()); r.skip_ws();
        if (r.pos < s.size() && s[r.pos] == ',') { ++r.pos; continue; }
        if (r.pos < s.size() && s[r.pos] == ']') { ++r.pos; break; }
        throw std::static_pointer_cast<BaseException>(ValueError::create("malformed JSON array"));
    }
    r.finish(); return out;
}
inline PyList<int64_t> py_json_loads_list_int(const std::string& s) {
    PyJsonReader r{s}; r.skip_ws();
    if (r.pos >= s.size() || s[r.pos++] != '[') throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON array"));
    auto out = py_list_make<int64_t>({}); r.skip_ws();
    if (r.pos < s.size() && s[r.pos] == ']') { ++r.pos; r.finish(); return out; }
    for (;;) {
        out->push_back(r.parse_int()); r.skip_ws();
        if (r.pos < s.size() && s[r.pos] == ',') { ++r.pos; continue; }
        if (r.pos < s.size() && s[r.pos] == ']') { ++r.pos; break; }
        throw std::static_pointer_cast<BaseException>(ValueError::create("malformed JSON array"));
    }
    r.finish(); return out;
}
inline PyDict<std::string, std::string> py_json_loads_dict_str(const std::string& s) {
    PyJsonReader r{s}; r.skip_ws();
    if (r.pos >= s.size() || s[r.pos++] != '{') throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON object"));
    auto out = py_dict_empty<std::string, std::string>(); r.skip_ws();
    if (r.pos < s.size() && s[r.pos] == '}') { ++r.pos; r.finish(); return out; }
    for (;;) {
        auto k = r.parse_str(); r.skip_ws();
        if (r.pos >= s.size() || s[r.pos++] != ':') throw std::static_pointer_cast<BaseException>(ValueError::create("expected ':'"));
        auto v = r.parse_str(); py_dict_set(out, k, v); r.skip_ws();
        if (r.pos < s.size() && s[r.pos] == ',') { ++r.pos; continue; }
        if (r.pos < s.size() && s[r.pos] == '}') { ++r.pos; break; }
        throw std::static_pointer_cast<BaseException>(ValueError::create("malformed JSON object"));
    }
    r.finish(); return out;
}
inline PyDict<std::string, int64_t> py_json_loads_dict_int(const std::string& s) {
    PyJsonReader r{s}; r.skip_ws();
    if (r.pos >= s.size() || s[r.pos++] != '{') throw std::static_pointer_cast<BaseException>(ValueError::create("expected JSON object"));
    auto out = py_dict_empty<std::string, int64_t>(); r.skip_ws();
    if (r.pos < s.size() && s[r.pos] == '}') { ++r.pos; r.finish(); return out; }
    for (;;) {
        auto k = r.parse_str(); r.skip_ws();
        if (r.pos >= s.size() || s[r.pos++] != ':') throw std::static_pointer_cast<BaseException>(ValueError::create("expected ':'"));
        auto v = r.parse_int(); py_dict_set(out, k, v); r.skip_ws();
        if (r.pos < s.size() && s[r.pos] == ',') { ++r.pos; continue; }
        if (r.pos < s.size() && s[r.pos] == '}') { ++r.pos; break; }
        throw std::static_pointer_cast<BaseException>(ValueError::create("malformed JSON object"));
    }
    r.finish(); return out;
}

#endif // UMIG_PY_RT_HPP
