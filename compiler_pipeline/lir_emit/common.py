"""Shared utilities for UIR target emitters."""
from __future__ import annotations

import json

KEYWORDS: dict[str, frozenset[str]] = {
    "javascript": frozenset("""
        await break case catch class const continue debugger default delete do else enum
        export extends false finally for function if implements import in instanceof interface
        let new null package private protected public return static super switch this throw
        true try typeof var void while with yield eval arguments process console String Number
        Boolean Array Map BigInt Math undefined NaN Infinity
    """.split()),
    "python": frozenset({
        "False", "None", "True", "and", "as", "assert", "async", "await", "break",
        "class", "continue", "def", "del", "elif", "else", "except", "finally",
        "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal",
        "not", "or", "pass", "raise", "return", "try", "while", "with", "yield",
    }),
    "c": frozenset({
        "auto", "break", "case", "char", "const", "continue", "default", "do",
        "double", "else", "enum", "extern", "float", "for", "goto", "if", "inline",
        "int", "long", "register", "restrict", "return", "short", "signed", "sizeof",
        "static", "struct", "switch", "typedef", "union", "unsigned", "void",
        "volatile", "while", "bool", "true", "false", "NULL", "stdin", "stdout", "stderr",
    }),
    "cpp": frozenset({
        "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor",
        "bool", "break", "case", "catch", "char", "class", "compl", "concept",
        "const", "consteval", "constexpr", "constinit", "const_cast", "continue",
        "co_await", "co_return", "co_yield", "decltype", "default", "delete", "do",
        "double", "dynamic_cast", "else", "enum", "explicit", "export", "extern",
        "false", "float", "for", "friend", "goto", "if", "inline", "int", "long",
        "mutable", "namespace", "new", "noexcept", "not", "not_eq", "nullptr",
        "operator", "or", "or_eq", "private", "protected", "public", "register",
        "reinterpret_cast", "requires", "return", "short", "signed", "sizeof",
        "static", "static_assert", "static_cast", "struct", "switch", "template",
        "this", "thread_local", "throw", "true", "try", "typedef", "typeid",
        "typename", "union", "unsigned", "using", "virtual", "void", "volatile",
        "wchar_t", "while", "xor", "xor_eq",
    }),
    "java": frozenset({
        "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char",
        "class", "const", "continue", "default", "do", "double", "else", "enum",
        "extends", "final", "finally", "float", "for", "goto", "if", "implements",
        "import", "instanceof", "int", "interface", "long", "native", "new", "null",
        "package", "private", "protected", "public", "return", "short", "static",
        "strictfp", "super", "switch", "synchronized", "this", "throw", "throws",
        "transient", "true", "false", "try", "void", "volatile", "while", "var",
    }),
    "rust": frozenset({
        "as", "async", "await", "break", "const", "continue", "crate", "dyn", "else",
        "enum", "extern", "false", "fn", "for", "if", "impl", "in", "let", "loop",
        "match", "mod", "move", "mut", "pub", "ref", "return", "self", "Self",
        "static", "struct", "super", "trait", "true", "type", "unsafe", "use",
        "where", "while", "abstract", "become", "box", "do", "final", "macro",
        "override", "priv", "try", "typeof", "unsized", "virtual", "yield",
    }),
    "csharp": frozenset({
        "abstract", "as", "base", "bool", "break", "byte", "case", "catch", "char",
        "checked", "class", "const", "continue", "decimal", "default", "delegate",
        "do", "double", "else", "enum", "event", "explicit", "extern", "false",
        "finally", "fixed", "float", "for", "foreach", "goto", "if", "implicit",
        "in", "int", "interface", "internal", "is", "lock", "long", "namespace",
        "new", "null", "object", "operator", "out", "override", "params", "private",
        "protected", "public", "readonly", "ref", "return", "sbyte", "sealed",
        "short", "sizeof", "stackalloc", "static", "string", "struct", "switch",
        "this", "throw", "true", "try", "typeof", "uint", "ulong", "unchecked",
        "unsafe", "ushort", "using", "virtual", "void", "volatile", "while", "var",
    }),
}
KEYWORDS["typescript"] = KEYWORDS["javascript"]


def safe_ident(name: str, lang: str) -> str:
    if name in ("self", "this") and lang not in ("javascript", "typescript"):
        return "self" if lang in ("python", "rust") else "this"
    cleaned = "".join(c if (c.isalnum() or c in "_.") else "_" for c in name)
    if not cleaned or (lang == "python" and cleaned[0].isdigit()):
        cleaned = f"um_{cleaned}" if cleaned else "um_ident"
    if cleaned in KEYWORDS[lang]:
        return f"um_{cleaned}"
    return cleaned


_C_ASCII_ESC: dict[int, str] = {
    **{b: f"\\{b:03o}" for b in range(32)},
    0x7F: "\\177",
    0x22: '\\"',
    0x5C: "\\\\",
    0x0A: "\\n",
    0x0D: "\\r",
    0x09: "\\t",
}

_RUST_ASCII_ESC: dict[int, str] = {
    **{b: f"\\u{{{b:x}}}" for b in range(32)},
    0x7F: "\\u{7f}",
    0x22: '\\"',
    0x5C: "\\\\",
    0x0A: "\\n",
    0x0D: "\\r",
    0x09: "\\t",
}


def escape_c_str(s: str) -> str:
    if s.isascii():
        return f'"{s.translate(_C_ASCII_ESC)}"'
    out = ['"']
    for b in s.encode("utf-8"):
        if b == 0x22:
            out.append('\\"')
        elif b == 0x5C:
            out.append("\\\\")
        elif b == 0x0A:
            out.append("\\n")
        elif b == 0x0D:
            out.append("\\r")
        elif b == 0x09:
            out.append("\\t")
        elif 32 <= b < 127:
            out.append(chr(b))
        else:
            out.append(f"\\{b:03o}")
    out.append('"')
    return "".join(out)


def escape_rust_str(s: str) -> str:
    if s.isascii():
        return f'"{s.translate(_RUST_ASCII_ESC)}"'
    out = ['"']
    for c in s:
        if c == '"':
            out.append('\\"')
        elif c == "\\":
            out.append("\\\\")
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        elif c == "\t":
            out.append("\\t")
        elif ord(c) < 32 or ord(c) == 127:
            out.append(f"\\u{{{ord(c):x}}}")
        else:
            out.append(c)
    out.append('"')
    return "".join(out)


def escape_json_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=True)


C_CPP_BITOPS_RUNTIME = r'''static inline uint32_t _um_rotl32(uint32_t x, int n) { n &= 31; return n ? ((x << n) | (x >> (32 - n))) : x; }
static inline uint32_t _um_rotr32(uint32_t x, int n) { n &= 31; return n ? ((x >> n) | (x << (32 - n))) : x; }
static inline uint64_t _um_rotl64(uint64_t x, int n) { n &= 63; return n ? ((x << n) | (x >> (64 - n))) : x; }
static inline uint64_t _um_rotr64(uint64_t x, int n) { n &= 63; return n ? ((x >> n) | (x << (64 - n))) : x; }
#if defined(__GNUC__) || defined(__clang__)
static inline int64_t _um_clz32(uint32_t x) { return x ? (int64_t)__builtin_clz(x) : 32; }
static inline int64_t _um_ctz32(uint32_t x) { return x ? (int64_t)__builtin_ctz(x) : 32; }
static inline int64_t _um_clz64(uint64_t x) { return x ? (int64_t)__builtin_clzll(x) : 64; }
static inline int64_t _um_ctz64(uint64_t x) { return x ? (int64_t)__builtin_ctzll(x) : 64; }
static inline int64_t _um_popcount32(uint32_t x) { return (int64_t)__builtin_popcount(x); }
static inline int64_t _um_popcount64(uint64_t x) { return (int64_t)__builtin_popcountll(x); }
static inline uint32_t _um_bswap32(uint32_t x) { return __builtin_bswap32(x); }
static inline uint64_t _um_bswap64(uint64_t x) { return __builtin_bswap64(x); }
#else
static inline int64_t _um_clz32(uint32_t x) { if (!x) return 32; int64_t n = 0; while (!(x & 0x80000000u)) { n++; x <<= 1; } return n; }
static inline int64_t _um_ctz32(uint32_t x) { if (!x) return 32; int64_t n = 0; while (!(x & 1u)) { n++; x >>= 1; } return n; }
static inline int64_t _um_clz64(uint64_t x) { if (!x) return 64; int64_t n = 0; while (!(x & 0x8000000000000000ULL)) { n++; x <<= 1; } return n; }
static inline int64_t _um_ctz64(uint64_t x) { if (!x) return 64; int64_t n = 0; while (!(x & 1ULL)) { n++; x >>= 1; } return n; }
static inline int64_t _um_popcount32(uint32_t x) { int64_t c = 0; while (x) { x &= x - 1; c++; } return c; }
static inline int64_t _um_popcount64(uint64_t x) { int64_t c = 0; while (x) { x &= x - 1; c++; } return c; }
static inline uint32_t _um_bswap32(uint32_t x) { return ((x & 0xFFu) << 24) | ((x & 0xFF00u) << 8) | ((x >> 8) & 0xFF00u) | ((x >> 24) & 0xFFu); }
static inline uint64_t _um_bswap64(uint64_t x) { uint64_t r = 0; for (int i = 0; i < 8; ++i) { r = (r << 8) | (x & 0xFFu); x >>= 8; } return r; }
#endif'''

C_SCALAR_TYPE_MAP: dict[str, str] = {
    "i64": "int64_t",
    "i32": "int32_t",
    "u8": "uint8_t",
    "u16": "uint16_t",
    "u32": "uint32_t",
    "u64": "uint64_t",
    "f64": "double",
    "bool": "bool",
    "char": "int64_t",
}

C_WRAP_USHR_TEMPLATES: dict[str, str] = {
    "wrap_add32": "(uint32_t)((uint32_t)({0}) + (uint32_t)({1}))",
    "wrap_sub32": "(uint32_t)((uint32_t)({0}) - (uint32_t)({1}))",
    "wrap_mul32": "(uint32_t)((uint32_t)({0}) * (uint32_t)({1}))",
    "wrap_add64": "(uint64_t)((uint64_t)({0}) + (uint64_t)({1}))",
    "wrap_sub64": "(uint64_t)((uint64_t)({0}) - (uint64_t)({1}))",
    "wrap_mul64": "(uint64_t)((uint64_t)({0}) * (uint64_t)({1}))",
    "ushr32": "((uint32_t)({0}) >> (({1}) & 31))",
    "ushr64": "((uint64_t)({0}) >> (({1}) & 63))",
}

C_STD_MATH_INTRINSICS: frozenset[str] = frozenset({
    "sqrt", "cbrt", "pow", "exp", "expm1", "log", "log1p", "log2", "log10",
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
    "floor", "ceil", "round", "trunc", "fabs", "fmod", "hypot", "copysign",
})
