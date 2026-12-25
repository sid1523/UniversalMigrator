"""Universal Intermediate Representation (UIR) for real-world 6-language migration."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

_INT_KINDS = frozenset(("i64", "i32", "u8", "u16", "u32", "u64"))
_UINT_KINDS = frozenset(("u8", "u16", "u32", "u64"))
_NUM_KINDS = frozenset(("i64", "i32", "u8", "u16", "u32", "u64", "f64"))
_BIT_WIDTHS = {"u8": 8, "u16": 16, "i32": 32, "u32": 32, "i64": 64, "u64": 64}


@dataclass(frozen=True, slots=True)
class UIRType:
    """Strongly typed value representation across Python, C, C++, Java, Rust, C#."""
    kind: str  # 'i64','i32','u8','u16','u32','u64','f64','bool','char','str','bytes','void','any','list','dict','tuple','opt','struct','enum'
    params: tuple[UIRType, ...] = ()
    name: str = ""
    bits: int = field(default=0, compare=False, repr=False)   # a signed number of C's that is narrower than its kind

    def __str__(self) -> str:
        if self.kind in ("struct", "enum"):
            return f"{self.kind}:{self.name}"
        if self.params:
            return f"{self.kind}[{', '.join(str(p) for p in self.params)}]"
        return self.kind

    @property
    def is_int(self) -> bool:
        return self.kind in _INT_KINDS

    @property
    def is_unsigned(self) -> bool:
        return self.kind in _UINT_KINDS

    @property
    def is_numeric(self) -> bool:
        return self.kind in _NUM_KINDS

    @property
    def bit_width(self) -> int:
        return _BIT_WIDTHS.get(self.kind, 64)


T_I64 = UIRType("i64")
T_LETTER = UIRType("i64", bits=-8)   # the number of a character, which prints as the character. Equal to any other i64.
T_I32 = UIRType("i32")
T_U8 = UIRType("u8")
T_U16 = UIRType("u16")
T_U32 = UIRType("u32")
T_U64 = UIRType("u64")
T_F64 = UIRType("f64")
T_BOOL = UIRType("bool")
T_CHAR = UIRType("char")
T_STR = UIRType("str")
T_BYTES = UIRType("bytes")
T_VOID = UIRType("void")
T_ANY = UIRType("any")


def t_list(elem: UIRType) -> UIRType:
    return UIRType("list", (elem,))


def t_dict(key: UIRType, val: UIRType) -> UIRType:
    return UIRType("dict", (key, val))


def t_tuple(*elems: UIRType) -> UIRType:
    return UIRType("tuple", elems)


def t_opt(inner: UIRType) -> UIRType:
    return UIRType("opt", (inner,))


def t_struct(name: str) -> UIRType:
    return UIRType("struct", (), name)


def t_enum(name: str) -> UIRType:
    return UIRType("enum", (), name)


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------

class UIRExpr:
    pass


@dataclass
class Lit(UIRExpr):
    ty: UIRType
    value: Any


@dataclass
class Var(UIRExpr):
    name: str
    ty: UIRType = T_ANY


@dataclass
class Unary(UIRExpr):
    op: str  # '-', '+', '!', '~'
    operand: UIRExpr
    ty: UIRType = T_ANY


@dataclass
class Binary(UIRExpr):
    op: str  # '+','-','*','/','//','%','**','==','!=','<','<=','>','>=','&&','||','&','|','^','<<','>>','>>>','in','not_in'
    left: UIRExpr
    right: UIRExpr
    ty: UIRType = T_ANY


@dataclass
class Ternary(UIRExpr):
    cond: UIRExpr
    then_expr: UIRExpr
    else_expr: UIRExpr
    ty: UIRType = T_ANY


@dataclass
class Cast(UIRExpr):
    expr: UIRExpr
    target_ty: UIRType
    ty: UIRType = field(init=False)

    def __post_init__(self) -> None:
        self.ty = self.target_ty


@dataclass
class Call(UIRExpr):
    callee: str
    args: list[UIRExpr]
    ty: UIRType = T_ANY


@dataclass
class MethodCall(UIRExpr):
    receiver: UIRExpr
    method: str
    args: list[UIRExpr]
    ty: UIRType = T_ANY


@dataclass
class StaticCall(UIRExpr):
    owner: str
    method: str
    args: list[UIRExpr]
    ty: UIRType = T_ANY


@dataclass
class FieldAccess(UIRExpr):
    receiver: UIRExpr
    field_name: str
    ty: UIRType = T_ANY


@dataclass
class Index(UIRExpr):
    receiver: UIRExpr
    index: UIRExpr
    ty: UIRType = T_ANY


@dataclass
class Slice(UIRExpr):
    receiver: UIRExpr
    start: UIRExpr | None
    stop: UIRExpr | None
    step: UIRExpr | None = None
    ty: UIRType = T_ANY


@dataclass
class ListLit(UIRExpr):
    elem_ty: UIRType
    items: list[UIRExpr]
    ty: UIRType = field(init=False)

    def __post_init__(self) -> None:
        self.ty = t_list(self.elem_ty)


@dataclass
class DictLit(UIRExpr):
    key_ty: UIRType
    val_ty: UIRType
    pairs: list[tuple[UIRExpr, UIRExpr]]
    ty: UIRType = field(init=False)

    def __post_init__(self) -> None:
        self.ty = t_dict(self.key_ty, self.val_ty)


@dataclass
class TupleLit(UIRExpr):
    items: list[UIRExpr]
    ty: UIRType = T_ANY


@dataclass
class NewStruct(UIRExpr):
    struct_name: str
    args: list[UIRExpr]
    named_args: dict[str, UIRExpr] = field(default_factory=dict)
    ty: UIRType = field(init=False)

    def __post_init__(self) -> None:
        self.ty = t_struct(self.struct_name)


@dataclass
class Intrinsic(UIRExpr):
    """Portable standard-library / bit-level / container operation."""
    name: str
    args: list[UIRExpr]
    ty: UIRType = T_ANY


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------

class UIRStmt:
    pass


@dataclass
class Decl(UIRStmt):
    name: str
    ty: UIRType
    init: UIRExpr | None = None
    is_const: bool = False


@dataclass
class Assign(UIRStmt):
    target: UIRExpr  # Var, Index, FieldAccess
    value: UIRExpr


@dataclass
class AugAssign(UIRStmt):
    target: UIRExpr
    op: str
    value: UIRExpr


@dataclass
class If(UIRStmt):
    cond: UIRExpr
    then_body: list[UIRStmt]
    else_body: list[UIRStmt] = field(default_factory=list)


@dataclass
class While(UIRStmt):
    cond: UIRExpr
    body: list[UIRStmt]


@dataclass
class DoWhile(UIRStmt):
    body: list[UIRStmt]
    cond: UIRExpr


@dataclass
class ForRange(UIRStmt):
    var: str
    var_ty: UIRType
    start: UIRExpr
    stop: UIRExpr
    step: UIRExpr | None
    body: list[UIRStmt]
    inclusive: bool = False


@dataclass
class ForEach(UIRStmt):
    var: str
    var_ty: UIRType
    iterable: UIRExpr
    body: list[UIRStmt]
    index_var: str | None = None
    over_map: bool = False   # made from a loop over the entries of a map


@dataclass
class SwitchCase:
    values: list[UIRExpr]  # empty means default
    body: list[UIRStmt]


@dataclass
class Switch(UIRStmt):
    expr: UIRExpr
    cases: list[SwitchCase]


@dataclass
class TryCatch(UIRStmt):
    try_body: list[UIRStmt]
    catch_var: str | None
    catch_type: str | None
    catch_body: list[UIRStmt]
    finally_body: list[UIRStmt] = field(default_factory=list)

    @property
    def kind_var(self) -> str | None:
        """The variable with the name of the caught error's class, see ``classes``."""
        return self.catch_type[3:] if (self.catch_type or "").startswith("um:") else None


@dataclass
class Throw(UIRStmt):
    exc_type: str
    message: UIRExpr


@dataclass
class Return(UIRStmt):
    value: UIRExpr | None = None


@dataclass
class Break(UIRStmt):
    pass


@dataclass
class Continue(UIRStmt):
    pass


@dataclass
class ExprStmt(UIRStmt):
    expr: UIRExpr


@dataclass
class Print(UIRStmt):
    args: list[UIRExpr]
    newline: bool = True
    stderr: bool = False
    sep: str = " "


# ---------------------------------------------------------------------------
# Top-level Declarations
# ---------------------------------------------------------------------------

@dataclass
class UIRParam:
    name: str
    ty: UIRType
    default: UIRExpr | None = None
    is_ref: bool = False


@dataclass
class UIRConst:
    name: str
    ty: UIRType
    value: UIRExpr
    is_public: bool = True


@dataclass
class UIREnum:
    name: str
    variants: list[tuple[str, int]]
    is_public: bool = True


@dataclass
class UIRField:
    name: str
    ty: UIRType
    default: UIRExpr | None = None


@dataclass
class UIRFunc:
    name: str
    params: list[UIRParam]
    return_ty: UIRType
    body: list[UIRStmt]
    is_public: bool = True
    is_static: bool = False
    is_ctor: bool = False
    # What the source says about it. ``classes`` settles these, nothing after it sees them.
    abstract: bool = False
    virtual: bool = False
    override: bool = False
    getter: bool = False     # read like a field
    making: bool = False     # only called to fill an object that nothing else holds yet, as a constructor is


@dataclass
class UIRStruct:
    name: str
    fields: list[UIRField]
    methods: list[UIRFunc] = field(default_factory=list)
    static_methods: list[UIRFunc] = field(default_factory=list)
    constants: list[UIRConst] = field(default_factory=list)
    is_public: bool = True
    base: str | None = None
    is_value: bool = False   # a C# struct, which assignment copies
    bases: list[str] = field(default_factory=list)   # what the source builds it on, see ``classes``
    interface: bool = False
    flat: bool = False       # Python: only one record for the whole family keeps what it does


@dataclass
class UIRModule:
    name: str
    source_lang: str
    constants: list[UIRConst] = field(default_factory=list)
    enums: list[UIREnum] = field(default_factory=list)
    structs: list[UIRStruct] = field(default_factory=list)
    functions: list[UIRFunc] = field(default_factory=list)
    main_body: list[UIRStmt] = field(default_factory=list)
    uses_cli: bool = False
    key_order: str = ""   # of every map: "sorted", "insertion" or "unknown", or the usual one of the language
    grids: bool = False   # C#: an array with two dimensions, ``int[,]``
    uses_files: bool = False
    uses_math: bool = False
    uses_regex: bool = False
    uses_json: bool = False
    source_files: list[str] = field(default_factory=list)
    resolutions: list[dict[str, object]] = field(default_factory=list)
    dispositions: list[dict[str, str]] = field(default_factory=list, compare=False)
    char_names: dict[str, bool] = field(default_factory=dict, compare=False, repr=False)
    verification: dict[str, Any] | None = field(default=None, compare=False, repr=False)
    lir_verification: dict[str, Any] | None = field(default=None, compare=False, repr=False)
