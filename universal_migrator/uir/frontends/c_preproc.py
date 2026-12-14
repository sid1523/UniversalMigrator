"""Hardened, high-speed C/C++ preprocessor for UIR frontends.

Security guarantees:
- Zero eval()/exec(): #if constant expressions use a safe recursive-descent parser.
- Strict include containment: local #include targets must remain within allowed search
  roots, reject symlinks/junctions, and satisfy strict byte and depth limits.
- Anti-macro-bomb protection: enforces per-line and total output expansion caps.
"""
from __future__ import annotations

import pathlib
import re
from typing import Callable

from migration_io import is_linked

MAX_INCLUDE_DEPTH = 32
MAX_INCLUDE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_LINE_EXPANSION = 512 * 1024
MAX_IF_EXPR_DEPTH = 64
MAX_INCLUDE_VISITS = 2000

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_SPLICE_RE = re.compile(r"\\\n")
_COMMENT_OR_STR_RE = re.compile(
    r"""(?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(?P<line>//[^\n]*)|(?P<block>/\*[\s\S]*?(?:\*/|$))"""
)
_EXPAND_SCAN_RE = re.compile(
    r"""(?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(?P<ident>[A-Za-z_][A-Za-z_0-9]*)"""
)
_DEFINE_FN_RE = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)\(([^)]*)\)\s*(.*)")
_DEFINE_OBJ_RE = re.compile(r"([A-Za-z_][A-Za-z_0-9]*)(?:\s+(.*))?")
_DEFINED_RE = re.compile(r"defined\s*\(\s*([A-Za-z_][A-Za-z_0-9]*)\s*\)|defined\s+([A-Za-z_][A-Za-z_0-9]*)")
_INCLUDE_QUOTED_RE = re.compile(r'"([^"]+)"')
_INCLUDE_ANGLE_RE = re.compile(r"<([^>]+)>")
_IF_TOK_RE = re.compile(
    r"""\s*(?:(0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9][0-9]*)[uUlL]*|'(?:\\.|[^'\\])'|(<<|>>|<=|>=|==|!=|&&|\|\||[?:|^&<>+\-*/%!~()]))"""
)


def _strip_comments_and_splice(text: str) -> str:
    """Single-pass C-engine regex comment stripping and backslash-newline splicing."""
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\\\n" in text:
        text = _SPLICE_RE.sub("", text)
    if "//" not in text and "/*" not in text:
        return text

    def _repl(m: re.Match[str]) -> str:
        if m.lastgroup == "str":
            return m.group(0)
        if m.lastgroup == "block":
            return "\n" * m.group(0).count("\n")
        return ""

    return _COMMENT_OR_STR_RE.sub(_repl, text)


class _SafeIfEvaluator:
    """Safe recursive-descent evaluator for C preprocessor #if integer expressions."""

    __slots__ = ("tokens", "pos", "depth")

    def __init__(self, expr: str) -> None:
        self.tokens: list[tuple[str, int | str]] = []
        i, n = 0, len(expr)
        while i < n:
            m = _IF_TOK_RE.match(expr, i)
            if not m:
                if expr[i].isspace():
                    i += 1
                    continue
                raise ValueError(f"unexpected token at offset {i}")
            num, op = m.group(1), m.group(2)
            raw = m.group(0).strip()
            if num is not None:
                if num.startswith(("0x", "0X")):
                    val = int(num, 16)
                elif num.startswith(("0b", "0B")):
                    val = int(num, 2)
                elif len(num) > 1 and num.startswith("0"):
                    val = int(num, 8)
                else:
                    val = int(num, 10)
                self.tokens.append(("INT", val))
            elif raw.startswith("'"):
                inner = raw[1:-1]
                if inner.startswith("\\") and len(inner) >= 2:
                    esc = {"n": 10, "r": 13, "t": 9, "0": 0, "\\": 92, "'": 39, '"': 34}
                    val = esc.get(inner[1], ord(inner[1]))
                else:
                    val = ord(inner[0]) if inner else 0
                self.tokens.append(("INT", val))
            elif op is not None:
                self.tokens.append(("OP", op))
            i = m.end()
        self.tokens.append(("EOF", ""))
        self.pos = 0
        self.depth = 0

    def _peek(self) -> tuple[str, int | str]:
        return self.tokens[self.pos]

    def _take_op(self, *ops: str) -> str | None:
        kind, val = self._peek()
        if kind == "OP" and val in ops:
            self.pos += 1
            return str(val)
        return None

    def evaluate(self) -> int:
        result = self._ternary()
        if self._peek()[0] != "EOF":
            raise ValueError("trailing tokens")
        return result

    def _ternary(self) -> int:
        cond = self._log_or()
        if self._take_op("?"):
            t_val = self._ternary()
            if not self._take_op(":"):
                raise ValueError("missing colon")
            f_val = self._ternary()
            return t_val if cond else f_val
        return cond

    def _log_or(self) -> int:
        v = self._log_and()
        while self._take_op("||"):
            r = self._log_and()
            v = 1 if (v or r) else 0
        return v

    def _log_and(self) -> int:
        v = self._bit_or()
        while self._take_op("&&"):
            r = self._bit_or()
            v = 1 if (v and r) else 0
        return v

    def _bit_or(self) -> int:
        v = self._bit_xor()
        while self._take_op("|"):
            v = v | self._bit_xor()
        return v

    def _bit_xor(self) -> int:
        v = self._bit_and()
        while self._take_op("^"):
            v = v ^ self._bit_and()
        return v

    def _bit_and(self) -> int:
        v = self._equality()
        while self._take_op("&"):
            v = v & self._equality()
        return v

    def _equality(self) -> int:
        v = self._relational()
        while (op := self._take_op("==", "!=")) is not None:
            r = self._relational()
            v = int(v == r) if op == "==" else int(v != r)
        return v

    def _relational(self) -> int:
        v = self._shift()
        while (op := self._take_op("<", "<=", ">", ">=")) is not None:
            r = self._shift()
            if op == "<":
                v = int(v < r)
            elif op == "<=":
                v = int(v <= r)
            elif op == ">":
                v = int(v > r)
            else:
                v = int(v >= r)
        return v

    def _shift(self) -> int:
        v = self._additive()
        while (op := self._take_op("<<", ">>")) is not None:
            r = self._additive()
            if r < 0 or r >= 64:
                v = 0
            elif op == "<<":
                v = v << r
            else:
                v = v >> r
        return v

    def _additive(self) -> int:
        v = self._multiplicative()
        while (op := self._take_op("+", "-")) is not None:
            r = self._multiplicative()
            v = (v + r) if op == "+" else (v - r)
        return v

    def _multiplicative(self) -> int:
        v = self._unary()
        while (op := self._take_op("*", "/", "%")) is not None:
            r = self._unary()
            if op == "*":
                v = v * r
            elif r == 0:
                v = 0
            elif op == "/":
                q = abs(v) // abs(r)
                v = -q if (v < 0) != (r < 0) else q
            else:
                q = abs(v) // abs(r)
                q = -q if (v < 0) != (r < 0) else q
                v = v - q * r
        return v

    def _unary(self) -> int:
        self.depth += 1
        if self.depth > MAX_IF_EXPR_DEPTH:
            raise ValueError("#if expression nesting exceeds safety bound")
        try:
            op = self._take_op("+", "-", "!", "~")
            if op == "+":
                return self._unary()
            if op == "-":
                return -self._unary()
            if op == "!":
                return 0 if self._unary() else 1
            if op == "~":
                return ~self._unary()
            return self._primary()
        finally:
            self.depth -= 1

    def _primary(self) -> int:
        kind, val = self._peek()
        if kind == "INT":
            self.pos += 1
            return int(val)
        if self._take_op("("):
            v = self._ternary()
            if not self._take_op(")"):
                raise ValueError("unclosed parenthesis")
            return v
        raise ValueError("expected an integer expression")


_SUBST_RE = re.compile(
    r"""(?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(?<!#)#\s*(?P<stringify>[A-Za-z_][A-Za-z_0-9]*)|(?P<ident>[A-Za-z_][A-Za-z_0-9]*)"""
)
_PASTE_RE = re.compile(
    r"""(?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(?P<paste>\s*##\s*)"""
)


def _detect_include_guard(lines: list[str]) -> str | None:
    """Detect classic `#ifndef GUARD / #define GUARD ... #endif` header guards."""
    n = len(lines)
    i = 0
    while i < n and not lines[i].strip():
        i += 1
    if i >= n:
        return None
    s1 = lines[i].strip()
    if not s1.startswith("#"):
        return None
    r1 = s1[1:].strip()
    guard: str | None = None
    if r1.startswith("ifndef"):
        toks = r1[6:].strip().split()
        if toks and _IDENT_RE.fullmatch(toks[0]):
            guard = toks[0]
    elif r1.startswith("if"):
        m = re.fullmatch(r"if\s+!\s*defined\s*(?:\(\s*([A-Za-z_][A-Za-z_0-9]*)\s*\)|([A-Za-z_][A-Za-z_0-9]*))", r1)
        if m:
            guard = m.group(1) or m.group(2)
    if not guard:
        return None

    j = i + 1
    while j < n and not lines[j].strip():
        j += 1
    if j >= n:
        return None
    s2 = lines[j].strip()
    if not s2.startswith("#"):
        return None
    r2 = s2[1:].strip()
    m_def = re.match(r"define\s+([A-Za-z_][A-Za-z_0-9]*)\b", r2)
    if not m_def or m_def.group(1) != guard:
        return None

    depth = 1
    k = j + 1
    while k < n:
        sk = lines[k].strip()
        if sk.startswith("#"):
            rk = sk[1:].strip().split(None, 1)
            kw = rk[0] if rk else ""
            if kw in ("if", "ifdef", "ifndef"):
                depth += 1
            elif kw in ("else", "elif") and depth == 1:
                return None
            elif kw == "endif":
                depth -= 1
                if depth == 0:
                    return guard if all(not lines[t].strip() for t in range(k + 1, n)) else None
        k += 1
    return None


class CPreprocessor:
    def __init__(
        self,
        include_dirs: list[pathlib.Path] | None = None,
        defines: dict[str, str] | None = None,
        is_cpp: bool = False,
        emit_includes: bool = True,
        read_include: Callable[[pathlib.Path], str] | None = None,
    ) -> None:
        self.read_include = read_include
        self.include_dirs = [pathlib.Path(d).resolve() for d in (include_dirs or [])]
        self.obj_macros: dict[str, str] = {}
        self.fn_macros: dict[str, tuple[list[str], str]] = {}
        self.pragma_once_files: set[pathlib.Path] = set()
        self.is_cpp = is_cpp
        self.emit_includes = emit_includes
        self._total_output_bytes = 0
        self._needs_more_lines = False
        self._resolve_cache: dict[tuple[pathlib.Path, str], pathlib.Path | None] = {}
        self._file_cache: dict[pathlib.Path, tuple[list[str], str | None]] = {}
        self._include_visits = 0
        if is_cpp:
            self.obj_macros["__cplusplus"] = "201703L"
        self.obj_macros["__STDC__"] = "1"
        self.obj_macros.update({
            "CHAR_BIT": "8",
            "SCHAR_MIN": "(-128)", "SCHAR_MAX": "127", "UCHAR_MAX": "255",
            "SHRT_MIN": "(-32768)", "SHRT_MAX": "32767", "USHRT_MAX": "65535",
            "INT_MIN": "(-2147483647 - 1)", "INT_MAX": "2147483647", "UINT_MAX": "4294967295u",
            "INT32_MIN": "(-2147483647 - 1)", "INT32_MAX": "2147483647", "UINT32_MAX": "4294967295u",
            "INT64_MAX": "9223372036854775807LL", "UINT64_MAX": "18446744073709551615ULL",
            "LONG_MIN": "(-2147483647L - 1L)", "LONG_MAX": "2147483647L", "ULONG_MAX": "4294967295UL",
            "LLONG_MIN": "(-9223372036854775807LL - 1LL)", "LLONG_MAX": "9223372036854775807LL", "ULLONG_MAX": "18446744073709551615ULL",
            "M_PI": "3.14159265358979323846", "M_E": "2.71828182845904523536",
        })
        if defines:
            for k, v in defines.items():
                self.obj_macros[k] = str(v)

    def process(self, text: str, current_file: pathlib.Path | None = None, depth: int = 0) -> str:
        if depth > MAX_INCLUDE_DEPTH:
            raise ValueError("include depth limit reached")
        clean = _strip_comments_and_splice(text)
        return self._process_lines(clean.split("\n"), current_file, depth)

    def _process_lines(self, lines: list[str], current_file: pathlib.Path | None, depth: int) -> str:
        if depth > MAX_INCLUDE_DEPTH:
            raise ValueError("include depth limit reached")
        out: list[str] = []
        # Stack of [parent_active, this_branch_active, any_branch_taken]
        cond_stack: list[list[bool]] = []
        idx = 0
        n_lines = len(lines)

        while idx < n_lines:
            line = lines[idx]
            idx += 1
            is_active = not cond_stack or cond_stack[-1][1]
            stripped = line.strip()
            if stripped.startswith("#"):
                rest = stripped[1:].strip()
                if not rest:
                    continue
                parts = rest.split(None, 1)
                directive = parts[0]
                arg = parts[1].strip() if len(parts) > 1 else ""
                if directive in ("elif", "else", "endif") and not cond_stack:
                    raise ValueError(f"unmatched #{directive}")
                if directive in ("else", "elif") and len(cond_stack[-1]) > 3:
                    raise ValueError(f"unexpected #{directive} after #else")

                if directive == "ifdef":
                    name = arg.split()[0] if arg else ""
                    cond = is_active and (name in self.obj_macros or name in self.fn_macros)
                    cond_stack.append([is_active, cond, cond])
                elif directive == "ifndef":
                    name = arg.split()[0] if arg else ""
                    cond = is_active and (name not in self.obj_macros and name not in self.fn_macros)
                    cond_stack.append([is_active, cond, cond])
                elif directive == "if":
                    cond = is_active and self._eval_if(arg)
                    cond_stack.append([is_active, cond, cond])
                elif directive == "elif":
                    if cond_stack:
                        frame = cond_stack[-1]
                        if frame[0] and not frame[2]:
                            cond = self._eval_if(arg)
                            frame[1] = cond
                            frame[2] = cond
                        else:
                            frame[1] = False
                elif directive == "else":
                    if cond_stack:
                        frame = cond_stack[-1]
                        frame[1] = frame[0] and not frame[2]
                        frame[2] = True
                        frame.append(True)
                elif directive == "endif":
                    if cond_stack:
                        cond_stack.pop()
                elif not is_active:
                    continue
                elif directive == "error":
                    raise ValueError(f"active #error: {arg}")
                elif directive == "pragma":
                    if arg.startswith("once") and current_file is not None:
                        self.pragma_once_files.add(current_file.resolve())
                elif directive == "define":
                    self._parse_define(arg)
                elif directive == "undef":
                    name = arg.split()[0] if arg else ""
                    self.obj_macros.pop(name, None)
                    self.fn_macros.pop(name, None)
                elif directive == "include":
                    inc = self._handle_include(arg, current_file, depth)
                    if inc:
                        out.append(inc)
                continue

            if not is_active:
                continue
            if depth > 0 and not self.emit_includes:
                continue
            if self.obj_macros or self.fn_macros:
                joined = 0
                self._needs_more_lines = False
                expanded = self._expand_line(line)
                while self._needs_more_lines and joined < 64 and idx < n_lines:
                    nxt_line = lines[idx]
                    if nxt_line.lstrip().startswith("#"):
                        break
                    line = line + "\n" + nxt_line
                    idx += 1
                    joined += 1
                    self._needs_more_lines = False
                    expanded = self._expand_line(line)
            else:
                expanded = line
            self._total_output_bytes += len(expanded) + 1
            if self._total_output_bytes > MAX_OUTPUT_BYTES:
                raise ValueError("preprocessor output exceeds safety bound")
            out.append(expanded)
        if cond_stack:
            raise ValueError("unterminated preprocessor conditional")
        return "\n".join(out)

    def _parse_define(self, arg: str) -> None:
        m = _DEFINE_FN_RE.match(arg)
        if m:
            name = m.group(1)
            params = [p.strip() for p in m.group(2).split(",") if p.strip()]
            body = m.group(3).strip()
            self.fn_macros[name] = (params, body)
            self.obj_macros.pop(name, None)
            return
        m2 = _DEFINE_OBJ_RE.match(arg)
        if m2:
            name = m2.group(1)
            body = (m2.group(2) or "").strip()
            self.obj_macros[name] = body
            self.fn_macros.pop(name, None)

    def _handle_include(self, arg: str, current_file: pathlib.Path | None, depth: int) -> str:
        m = _INCLUDE_QUOTED_RE.match(arg)
        quoted = True
        if not m:
            m = _INCLUDE_ANGLE_RE.match(arg)
            quoted = False
        if not m:
            raise ValueError(f"unsupported #include: {arg}")
        rel = m.group(1)
        if (
            "\x00" in rel
            or "\\" in rel
            or ":" in rel
            or pathlib.PurePosixPath(rel).is_absolute()
            or pathlib.PureWindowsPath(rel).is_absolute()
            or pathlib.Path(rel).anchor
        ):
            raise ValueError(f"invalid #include path: {rel}")
        search: list[pathlib.Path] = []
        if quoted and current_file is not None:
            try:
                if not is_linked(current_file.lstat()):
                    search.append(current_file.resolve().parent)
            except OSError:
                pass
        search.extend(self.include_dirs)
        for root_dir in search:
            key = (root_dir, rel)
            if key in self._resolve_cache:
                cand = self._resolve_cache[key]
                if cand is None:
                    continue
            else:
                try:
                    cand_raw = root_dir / rel
                    cand = cand_raw.resolve(strict=True)
                    if not cand.is_relative_to(root_dir):
                        self._resolve_cache[key] = None
                        continue
                    if is_linked(cand_raw.lstat()) or is_linked(cand.lstat()) or not cand.is_file():
                        self._resolve_cache[key] = None
                        continue
                except OSError:
                    self._resolve_cache[key] = None
                    continue
                self._resolve_cache[key] = cand
            if cand in self.pragma_once_files:
                return ""
            cached = self._file_cache.get(cand)
            if cached is None:
                try:
                    if self.read_include is not None:
                        raw = self.read_include(cand)
                        if len(raw.encode("utf-8")) > MAX_INCLUDE_BYTES:
                            raise ValueError(f"included header exceeds {MAX_INCLUDE_BYTES} bytes: {rel}")
                    else:
                        with cand.open("rb") as f:
                            data = f.read(MAX_INCLUDE_BYTES + 1)
                        if len(data) > MAX_INCLUDE_BYTES:
                            raise ValueError(f"included header exceeds {MAX_INCLUDE_BYTES} bytes: {rel}")
                        raw = data.decode("utf-8-sig")
                except OSError as exc:
                    raise ValueError(f"could not read included header: {rel}") from exc
                inc_lines = _strip_comments_and_splice(raw).split("\n")
                guard = _detect_include_guard(inc_lines)
                cached = (inc_lines, guard)
                self._file_cache[cand] = cached
            else:
                inc_lines, guard = cached
            if guard and guard in self.obj_macros:
                return ""
            if self._include_visits >= MAX_INCLUDE_VISITS:
                raise ValueError(f"include visit limit reached: {rel}")
            self._include_visits += 1
            return self._process_lines(inc_lines, cand, depth + 1)
        if quoted:
            raise ValueError(f"unresolved local include: {rel}")
        return ""

    def _eval_if(self, expr: str) -> bool:
        def repl_defined(m: re.Match[str]) -> str:
            nm = m.group(1) or m.group(2)
            return "1" if (nm in self.obj_macros or nm in self.fn_macros) else "0"

        e = _DEFINED_RE.sub(repl_defined, expr)
        e = self._expand_line(e)
        # Undefined identifiers are zero, but preserve integer suffixes, hex and char literals.
        e = re.sub(r"""'(?:\\.|[^'\\])'|\b[A-Za-z_][A-Za-z_0-9]*\b""",
                   lambda m: m[0] if m[0].startswith("'") else "0", e)
        try:
            return bool(_SafeIfEvaluator(e).evaluate())
        except ValueError as exc:
            raise ValueError(f"unsupported #if expression: {expr}") from exc

    def _expand_line(self, line: str, max_passes: int = 24) -> str:
        cur = line
        for _ in range(max_passes):
            nxt = self._expand_once(cur)
            if nxt is cur or nxt == cur:
                break
            if len(nxt) > MAX_LINE_EXPANSION:
                raise ValueError("macro expansion exceeds line safety limit")
            cur = nxt
        return cur

    def _expand_once(self, text: str) -> str:
        obj_macros = self.obj_macros
        fn_macros = self.fn_macros
        if not obj_macros and not fn_macros:
            return text
        out: list[str] = []
        acc_len = 0
        pos = 0
        n = len(text)
        changed = False

        def _append(chunk: str) -> None:
            nonlocal acc_len
            acc_len += len(chunk)
            if acc_len > MAX_LINE_EXPANSION:
                raise ValueError("macro expansion exceeds line safety limit")
            out.append(chunk)

        for m in _EXPAND_SCAN_RE.finditer(text):
            m_start = m.start()
            if m_start < pos:
                continue
            if m.lastgroup == "str":
                if changed:
                    if m_start > pos:
                        _append(text[pos:m_start])
                    _append(m.group(0))
                    pos = m.end()
                continue
            name = m.group(0)
            j = m.end()
            if name in fn_macros:
                k = j
                while k < n and text[k] in " \t\n":
                    k += 1
                if k < n and text[k] == "(":
                    args, end_pos, closed = self._read_macro_args(text, k)
                    if not closed:
                        self._needs_more_lines = True
                        return text
                    params, body = fn_macros[name]
                    if params and params[-1] == "...":
                        fixed = params[:-1]
                        if len(args) >= len(fixed):
                            if not changed:
                                changed = True
                                if m_start > 0:
                                    _append(text[:m_start])
                            elif m_start > pos:
                                _append(text[pos:m_start])
                            mapping = dict(zip(fixed, args[: len(fixed)]))
                            mapping["__VA_ARGS__"] = ", ".join(args[len(fixed) :])
                            _append(self._subst_params(body, mapping))
                            pos = end_pos
                            continue
                    elif len(args) == len(params):
                        if not changed:
                            changed = True
                            if m_start > 0:
                                _append(text[:m_start])
                        elif m_start > pos:
                            _append(text[pos:m_start])
                        _append(self._subst_params(body, dict(zip(params, args))))
                        pos = end_pos
                        continue
            if name in obj_macros:
                val = obj_macros[name]
                if val != name:
                    if not changed:
                        changed = True
                        if m_start > 0:
                            _append(text[:m_start])
                    elif m_start > pos:
                        _append(text[pos:m_start])
                    _append(val)
                    pos = j
                    continue
        if not changed:
            return text
        if pos < n:
            _append(text[pos:])
        return "".join(out)

    @staticmethod
    def _read_macro_args(text: str, lparen: int) -> tuple[list[str], int, bool]:
        args: list[str] = []
        buf: list[str] = []
        depth = 0
        i = lparen + 1
        n = len(text)
        while i < n:
            c = text[i]
            if c in ('"', "'"):
                q = c
                buf.append(c)
                i += 1
                while i < n:
                    ch = text[i]
                    buf.append(ch)
                    i += 1
                    if ch == "\\" and i < n:
                        buf.append(text[i])
                        i += 1
                    elif ch == q:
                        break
                continue
            if c == "(":
                depth += 1
                buf.append(c)
            elif c == ")":
                if depth == 0:
                    arg_s = "".join(buf).strip()
                    if arg_s or args:
                        args.append(arg_s)
                    return args, i + 1, True
                depth -= 1
                buf.append(c)
            elif c == "," and depth == 0:
                args.append("".join(buf).strip())
                buf = []
            else:
                buf.append(c)
            i += 1
        return args, i, False

    @staticmethod
    def _subst_params(body: str, mapping: dict[str, str]) -> str:
        def repl(m: re.Match[str]) -> str:
            if m.lastgroup == "str":
                return m.group(0)
            if m.lastgroup == "stringify":
                p = m.group("stringify")
                if p in mapping:
                    escaped = mapping[p].replace("\\", "\\\\").replace('"', '\\"')
                    return f'"{escaped}"'
                return m.group(0)
            nm = m.group("ident")
            return mapping.get(nm, nm)

        res = _SUBST_RE.sub(repl, body)
        if "##" in res:
            res = _PASTE_RE.sub(lambda m: m.group(0) if m.lastgroup == "str" else "", res)
        return res
