"""Shared helpers and canonical intrinsic contract for UIR emitters."""
from __future__ import annotations

from compiler_pipeline.lir_emit.common import safe_ident
from universal_migrator.uir.math_ops import SHARED_MATH

# Canonical list of UIR intrinsics that every emitter (Python, C, C++, Java, Rust, C#)
# must support for complete 6x6 translation parity.
CANONICAL_INTRINSICS: frozenset[str] = frozenset({
    # Bitwise / wrapping
    "wrap_add32", "wrap_sub32", "wrap_mul32",
    "wrap_add64", "wrap_sub64", "wrap_mul64",
    "rotl32", "rotr32", "rotl64", "rotr64",
    "clz32", "ctz32", "clz64", "ctz64",
    "popcount32", "popcount64", "bswap32", "bswap64",
    "ushr32", "ushr64",
    # Math
    "fdiv", "fmod_py", "gcd", "lcm", "isqrt",
    "abs", "min", "max", "clamp",
    *SHARED_MATH, "cbrt", "expm1", "log1p", "log2",
    "round", "trunc", "fabs", "fmod", "hypot", "copysign",
    "isnan", "isinf", "isfinite",
    # String
    "str_len", "str_utf16_len", "str_byte_len", "str_char_at", "str_byte_at",
    "str_slice", "str_concat", "str_repeat", "str_reverse",
    "str_find", "str_rfind", "str_count", "str_contains",
    "str_starts", "str_ends", "str_replace", "str_split", "str_join",
    "str_strip", "str_lstrip", "str_rstrip", "str_lower", "str_upper",
    "str_from_int", "str_from_uint", "str_from_float", "str_from_bool", "str_from_char", "str_from_py_float", "str_from_js_number", "f64_fixed",
    "str_to_int", "str_to_int_base", "str_to_float",
    "str_hex_lower", "str_hex_upper",
    "str_is_digit", "str_is_alpha", "str_is_alnum",
    "str_is_space", "str_is_upper", "str_is_lower",
    "str_to_chars", "str_filter_not_in", "str_dedup", "c_str_byte",
    "char_is_digit", "char_is_alpha", "char_is_alnum",
    "char_is_space", "char_to_lower", "char_to_upper",
    "ord", "chr",
    # Bytes
    "str_to_bytes", "bytes_to_str", "bytes_new", "bytes_len",
    "bytes_get", "bytes_set", "bytes_push", "bytes_append",
    "bytes_slice", "bytes_eq", "bytes_fill", "bytes_copy",
    "bytes_to_hex", "bytes_concat",
    # List
    "list_len", "list_get", "list_set", "list_push", "list_pop",
    "list_slice", "list_concat", "list_copy", "list_sort", "list_reverse",
    "list_contains", "list_find", "list_zeros", "list_fill",
    "list_clear", "list_extend", "bisect_left", "bisect_right",
    # Dict
    "dict_len", "dict_get", "dict_get_or", "dict_set",
    "dict_has", "dict_del", "dict_keys",
    # CLI / IO
    "cli_argc", "cli_arg", "cli_exit",
    "file_read", "file_write", "file_exists", "file_size", "stdin_read",
    # Errors in C and Rust, see ``uir.error_flags``
    "error_set", "error_is", "error_kind", "error_text", "error_clear", "error_stop", "zero_value",
})


def emit_c_style_char_intrinsic(name: str, arg: str) -> str | None:
    """Shared C/C++/Java/C# ASCII character intrinsic templates (eliminates 4x duplication)."""
    if name == "char_is_digit":
        return f"(({arg}) >= 48 && ({arg}) <= 57)"
    if name == "char_is_alpha":
        return f"((({arg}) >= 65 && ({arg}) <= 90) || (({arg}) >= 97 && ({arg}) <= 122))"
    if name == "char_is_alnum":
        return f"((({arg}) >= 48 && ({arg}) <= 57) || (({arg}) >= 65 && ({arg}) <= 90) || (({arg}) >= 97 && ({arg}) <= 122))"
    if name == "char_is_space":
        return f"(({arg}) == 32 || (({arg}) >= 9 && ({arg}) <= 13))"
    if name == "char_to_lower":
        return f"((({arg}) >= 65 && ({arg}) <= 90) ? (({arg}) + 32) : ({arg}))"
    if name == "char_to_upper":
        return f"((({arg}) >= 97 && ({arg}) <= 122) ? (({arg}) - 32) : ({arg}))"
    return None


_PYTHON_CALLS = frozenset({
    "abs", "all", "any", "bool", "bytearray", "bytes", "chr", "dict", "divmod", "enumerate", "float", "format", "int", "isinstance", "iter", "len", "list", "map", "max", "min", "next",
    "open", "ord", "pow", "print", "range", "repr", "reversed", "round", "set", "sorted", "str", "sum", "tuple", "type", "zip", "math", "sys", "re",
})


class BaseUIREmitter:
    """Common base class for UIR target emitters."""

    LANG: str = ""
    _INTRINSIC_TEMPLATES: dict[str, str] = {}
    _INTRINSIC_PREFIX_GROUPS: tuple[tuple[frozenset[str], str], ...] = ()

    def prepare(self, mod, include_main: bool) -> None:
        """Reserve identifiers and resolve surviving external calls in one walk."""
        from universal_migrator.uir.closure import walk_ir
        from universal_migrator.uir.discovery import resolve
        from universal_migrator.uir.nodes import Intrinsic

        names: set[str] = set()
        external = []
        for item in walk_ir(mod):
            if isinstance(item, Intrinsic):
                if item.name.startswith(("math.", "Math.")):
                    external.append(item)
                continue
            for field in ("name", "var", "index_var", "catch_var", "kind_var", "field_name"):
                if value := getattr(item, field, None):
                    names.add(value)
        # A module can be emitted for several targets. Retain source binding
        # decisions, replacing only target-specific discovery results.
        mod.resolutions[:] = [r for r in mod.resolutions if r["method"] == "identifier_correction"]
        if external:
            templates = resolve(mod, self.LANG, external)
            self._INTRINSIC_TEMPLATES = {**self._INTRINSIC_TEMPLATES, **templates}
        self._identifiers = {}
        taken = {"_um_math"} if self.LANG == "python" else {"java", "Math"} if self.LANG == "java" else set()
        if include_main and mod.main_body and self.LANG in ("python", "c", "rust", "cpp"):
            taken.add("main")
        if self.LANG == "python" and mod.source_lang != "python":   # a variable named len would hide what the written code calls
            from universal_migrator.uir.closed import walk
            from universal_migrator.uir.nodes import Decl, ForEach, ForRange, UIRFunc

            parts = [mod.functions, mod.structs, mod.main_body]
            own = {c.name for c in mod.constants} | {f.name for f in mod.functions}
            for n in walk(parts):
                own |= {n.name} if isinstance(n, Decl) else {n.var} if isinstance(n, (ForEach, ForRange)) else {p.name for p in n.params} if isinstance(n, UIRFunc) else set()
            taken |= own & _PYTHON_CALLS
        # Allocate escaped keywords first to retain stable spellings for old clients.
        for name in sorted(names, key=lambda n: (safe_ident(n, self.LANG) == n, n)):
            base = self.id(name)
            if base == "main" and base in taken:
                base = "_um_user_main"
            candidate, i = base, 2
            while candidate in taken:
                candidate = f"{base}_{i}"
                i += 1
            taken.add(candidate)
            self._identifiers[name] = candidate

    def array_field(self, f) -> str | None:
        """What a field that is an array of known length starts with, or None for any other field."""
        from universal_migrator.uir.nodes import T_BYTES, T_I64, Intrinsic, Lit

        length = getattr(f, "length", None)
        if not isinstance(length, int) or length <= 0 or f.ty == T_BYTES or f.ty.kind != "list" or not f.ty.params:
            return None
        separate = getattr(self, "separate_items", None)
        if separate and f.ty.params[0].kind in ("list", "dict", "struct"):   # the fill of this language repeats one object
            if length > 4096:
                raise ValueError(f"field {f.name}: an array of {length} structures is too long to write out")
            return separate(f.ty, length)
        return self.expr(Intrinsic("list_zeros", [Lit(T_I64, length)], f.ty))

    @staticmethod
    def uses(mod, prefix: str) -> bool:
        """Whether a program calls an intrinsic of this family."""
        from universal_migrator.uir.closed import walk
        from universal_migrator.uir.nodes import Intrinsic
        return any(isinstance(n, Intrinsic) and n.name.startswith(prefix) for n in walk([mod.structs, mod.functions, mod.main_body]))

    @staticmethod
    def typed_errors(mod) -> bool:
        """Whether errors carry the name of their class, see ``universal_migrator.uir.classes``."""
        from universal_migrator.uir.closed import walk
        from universal_migrator.uir.nodes import Throw, TryCatch
        return any((isinstance(n, Throw) and n.exc_type.startswith("um:")) or (isinstance(n, TryCatch) and n.kind_var)
                   for n in walk([mod.structs, mod.functions, mod.main_body]))

    def id(self, name: str) -> str:
        return getattr(self, "_identifiers", {}).get(name) or safe_ident(name, self.LANG)

    def emit_lir(self, lir_mod, *, include_main: bool = True) -> str:
        """Emit target source code directly from a validated umig-lir-v1 module."""
        from compiler_pipeline.lir_emit.structure import lir_to_structured

        structured = lir_to_structured(lir_mod)
        self.prepare(structured, include_main)
        flags = lir_mod.setdefault("module_flags", {})
        flags["resolutions"] = list(structured.resolutions)
        return self.emit(structured, include_main=include_main)

    def _dispatch_intrinsic(self, name: str, args: list[str], **extra: str) -> str | None:
        tmpl = self._INTRINSIC_TEMPLATES.get(name)
        if tmpl is not None:
            return tmpl.format(*args, **extra) if extra else tmpl.format(*args)
        for names, prefix in self._INTRINSIC_PREFIX_GROUPS:
            if name in names:
                return f"{prefix}{name}({', '.join(args)})"
        return None

    def _emit_brace_if(self, st, indent: int, *, else_if: bool = True) -> list[str]:
        from universal_migrator.uir.nodes import If
        pad = "    " * indent
        out = [f"{pad}if ({self.expr(st.cond)}) {{"]
        out.extend(self.stmts(st.then_body, indent + 1))
        if st.else_body:
            if else_if and len(st.else_body) == 1 and isinstance(st.else_body[0], If):
                sub = self.stmts(st.else_body, indent)
                sub[0] = f"{pad}}} else " + sub[0][len(pad):]
                out.extend(sub)
            else:
                out.append(f"{pad}}} else {{")
                out.extend(self.stmts(st.else_body, indent + 1))
                out.append(f"{pad}}}")
        else:
            out.append(f"{pad}}}")
        return out

    def _emit_brace_while(self, st, indent: int) -> list[str]:
        pad = "    " * indent
        return [f"{pad}while ({self.expr(st.cond)}) {{", *self.stmts(st.body, indent + 1), f"{pad}}}"]

    def _emit_brace_dowhile(self, st, indent: int) -> list[str]:
        pad = "    " * indent
        return [f"{pad}do {{", *self.stmts(st.body, indent + 1), f"{pad}}} while ({self.expr(st.cond)});"]

    def _emit_brace_for_range(self, st, indent: int, vt: str, *, dynamic_step: bool = False) -> list[str]:
        from universal_migrator.uir.nodes import Lit
        pad = "    " * indent
        v = self.id(st.var)
        cmp = "<=" if st.inclusive else "<"
        step_s = self.expr(st.step) if st.step is not None else "1"
        if st.step is not None and isinstance(st.step, Lit) and isinstance(st.step.value, int) and st.step.value < 0:
            cmp = ">=" if st.inclusive else ">"
        elif dynamic_step and st.step is not None and not isinstance(st.step, Lit):
            stop_v = f"_um_stop_{indent}"
            step_v = f"_um_step_{indent}"
            return [
                f"{pad}{{ {vt} {stop_v} = {self.expr(st.stop)}; {vt} {step_v} = {step_s};",
                f"{pad}for ({vt} {v} = {self.expr(st.start)}; ({step_v} > 0 ? ({v} {cmp} {stop_v}) : ({v} > {stop_v})); {v} += {step_v}) {{",
                *self.stmts(st.body, indent + 1),
                f"{pad}}} }}",
            ]
        return [
            f"{pad}for ({vt} {v} = {self.expr(st.start)}; {v} {cmp} {self.expr(st.stop)}; {v} += {step_s}) {{",
            *self.stmts(st.body, indent + 1),
            f"{pad}}}",
        ]

    def _emit_brace_switch(self, st, indent: int, decl_ty: str, cmp_fn=None) -> list[str]:
        pad = "    " * indent
        scrut = f"_um_sw_{indent}"
        out = [f"{pad}{{ {decl_ty} {scrut} = {self.expr(st.expr)};"]
        first = True
        default_c = None
        for c in st.cases:
            if not c.values:
                default_c = c
                continue
            if cmp_fn is not None:
                cond = " || ".join(cmp_fn(scrut, self.expr(v)) for v in c.values)
            else:
                cond = " || ".join(f"({scrut} == {self.expr(v)})" for v in c.values)
            kw = "if" if first else "else if"
            first = False
            out.append(f"{pad}{kw} ({cond}) {{")
            out.extend(self.stmts(c.body, indent + 1))
            out.append(f"{pad}}}")
        if default_c is not None:
            if first:
                out.extend(self.stmts(default_c.body, indent))
            else:
                out.append(f"{pad}else {{")
                out.extend(self.stmts(default_c.body, indent + 1))
                out.append(f"{pad}}}")
        out.append(f"{pad}}}")
        return out

    def _unused(self, e) -> str:
        """An expression whose value nothing uses, as a statement."""
        return self.expr(e)

    def _emit_brace_simple(self, st, pad: str) -> str | None:
        from universal_migrator.uir.nodes import Break, Continue, ExprStmt, Return
        if isinstance(st, Return):
            return f"{pad}return{' 0' if getattr(self, '_in_main', False) else ''};" if st.value is None else f"{pad}return {self.expr(st.value)};"
        if isinstance(st, Break):
            return f"{pad}break;"
        if isinstance(st, Continue):
            return f"{pad}continue;"
        if isinstance(st, ExprStmt):
            return f"{pad}{self._unused(st.expr)};"
        return None

    def _emit_brace_try_catch(self, st, indent: int, catch_var_fmt: str, kind_fmt: str = "") -> list[str]:
        pad = "    " * indent
        out = [f"{pad}try {{", *self.stmts(st.try_body, indent + 1)]
        self._caught = getattr(self, "_caught", [])
        self._caught.append(f"_um_e{len(self._caught) or ''}")
        out.append(f"{pad}}} catch (Exception {self._caught[-1]}) {{")
        if st.catch_var:
            out.append(f"{pad}    {catch_var_fmt.format(var=self.id(st.catch_var)).replace('_um_e.', self._caught[-1] + '.')}")
        if st.kind_var:
            out.append(f"{pad}    " + kind_fmt.format(var=self.id(st.kind_var), e=self._caught[-1]))
        out.extend(self.stmts(st.catch_body, indent + 1))
        self._caught.pop()
        if st.finally_body:
            out.append(f"{pad}}} finally {{")
            out.extend(self.stmts(st.finally_body, indent + 1))
        out.append(f"{pad}}}")
        return out
