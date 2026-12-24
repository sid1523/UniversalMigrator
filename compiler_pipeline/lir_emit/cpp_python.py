"""C++17 implementations of selected Python sequence and arithmetic operations."""

RUNTIME = r"""
#include <optional>
#include <charconv>

static inline int64_t _um_from_bytes(const std::vector<uint8_t>& data, bool little) {
    int64_t result = 0;
    for (size_t i = 0; i < data.size(); ++i) {
        if (result > INT64_MAX / 256) throw std::overflow_error("int.from_bytes outside int64");
        result = result * 256 + data[little ? data.size() - 1 - i : i];
    }
    return result;
}
static double _um_py_divide(double a, double b) {
    if (!b) throw std::domain_error("division by zero");
    return a / b;
}

static std::string _um_py_float(double x) {
    if (std::isnan(x)) return "nan";
    if (std::isinf(x)) return x < 0 ? "-inf" : "inf";
    char buf[64];
    double magnitude = std::fabs(x);
    auto fmt = magnitude != 0 && (magnitude < 1e-4 || magnitude >= 1e16)
        ? std::chars_format::scientific : std::chars_format::fixed;
    auto r = std::to_chars(buf, buf + sizeof(buf), x, fmt);
    if (r.ec != std::errc{}) throw std::range_error("cannot format float");
    std::string text(buf, r.ptr);
    if (text.find_first_of(".e") == std::string::npos) text += ".0";
    return text;
}

// Recover the quotient from the remainder before rounding, including 1.0 // 0.1.
static double _um_py_divmod(double a, double b, bool remainder) {
    if (b == 0) throw std::domain_error("division by zero");
    double r = std::fmod(a, b);
    double q = (a - r) / b;
    if (r != 0 && (r < 0) != (b < 0)) { r += b; q -= 1; }
    if (remainder) return r == 0 ? std::copysign(0.0, b) : r;
    if (q == 0) return std::copysign(0.0, a / b);
    double f = std::floor(q);
    return q - f > 0.5 ? f + 1 : f;
}

static int64_t _um_py_checked(int64_t a, int64_t b, char op) {
    bool overflow;
    if (op == '+') {
        overflow = b > 0 ? a > INT64_MAX - b : a < INT64_MIN - b;
        if (!overflow) return a + b;
    } else if (op == '-') {
        overflow = b > 0 ? a < INT64_MIN + b : a > INT64_MAX + b;
        if (!overflow) return a - b;
    } else {
        if (!a || !b) return 0;
        if (a > 0) overflow = b > 0 ? a > INT64_MAX / b : b < INT64_MIN / a;
        else overflow = b > 0 ? a < INT64_MIN / b : a < INT64_MAX / b;
        if (!overflow) return a * b;
    }
    throw std::overflow_error("Python integer outside int64");
}

static void _um_py_update(int64_t& a, int64_t b, char op) {
    a = _um_py_checked(a, b, op);
}

static int64_t _um_py_index(int64_t n, int64_t i) {
    if (i < 0) i += n;
    if (i < 0 || i >= n) throw std::out_of_range("sequence index out of range");
    return i;
}

template<class V> static decltype(auto) _um_py_at(V&& v, int64_t i) {
    return v.at(_um_py_index((int64_t)v.size(), i));
}

// Offsets include the terminal sentinel, so slices never split a UTF-8 code point.
static std::vector<size_t> _um_offsets(const std::string& s) {
    std::vector<size_t> offsets;
    for (size_t i = 0; i < s.size(); ++i)
        if (((unsigned char)s[i] & 0xc0) != 0x80) offsets.push_back(i);
    offsets.push_back(s.size());
    return offsets;
}

static std::string _um_py_char(const std::string& s, int64_t i) {
    auto offsets = _um_offsets(s);
    i = _um_py_index((int64_t)offsets.size() - 1, i);
    return s.substr(offsets[i], offsets[i+1] - offsets[i]);
}

static int64_t _um_py_ord(const std::string& s) {
    if (_um_text_length(s, false) != 1) throw std::invalid_argument("ord requires one code point");
    unsigned char b = s.front();
    int64_t cp = b < 128 ? b : b & (b < 224 ? 31 : b < 240 ? 15 : 7);
    for (size_t i = 1; i < s.size(); ++i) cp = (cp << 6) | (s[i] & 63);
    return cp;
}

template<class Seq> static Seq _um_py_slice(const Seq& seq, std::optional<int64_t> start,
                                           std::optional<int64_t> stop, int64_t step) {
    if (!step) throw std::invalid_argument("slice step cannot be zero");
    Seq result;
    std::vector<size_t> offsets;
    int64_t n = (int64_t)seq.size();
    if constexpr (std::is_same_v<Seq, std::string>) {
        offsets = _um_offsets(seq);
        n = (int64_t)offsets.size() - 1;
    }
    auto bound = [=](int64_t i) {
        if (i < 0) i += n;
        return step > 0 ? std::clamp<int64_t>(i, 0, n) : std::clamp<int64_t>(i, -1, n - 1);
    };
    int64_t i = start ? bound(*start) : step > 0 ? 0 : n - 1;
    int64_t end = stop ? bound(*stop) : step > 0 ? n : -1;
    while (step > 0 ? i < end : i > end) {
        if constexpr (std::is_same_v<Seq, std::string>)
            result.append(seq, offsets[i], offsets[i + 1] - offsets[i]);
        else result.push_back(seq[i]);
        if (step > 0 ? step >= end - i : step <= end - i) break;
        i += step;
    }
    return result;
}

static int64_t _um_py_round(double x) {
    if (!std::isfinite(x) || x >= 0x1p63 || x < -0x1p63)
        throw std::overflow_error("round outside int64");
    double base = std::floor(x), fraction = x - base;
    int64_t i = (int64_t)base;
    return i + (fraction > 0.5 || (fraction == 0.5 && i % 2 != 0));
}
"""
