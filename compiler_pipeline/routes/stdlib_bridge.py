"""Route-ready stdlib and user-adapter bridge over stdlib_registry and adapter_catalogs.

Provides O(1) symbol resolution, safe argument rendering, built-in C/C++
``adapter_catalogs/library_rules.json`` integration, ``adapter_catalogs/runtime.py``
fallback for the 6 core languages, and validated user-supplied ``--adapters``
JSON rule sets that override ``universal_migrator.stdlib_registry`` cleanly.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from string import Formatter
from typing import Any

from adapter_catalogs import runtime as adapter_runtime
from universal_migrator import languages, stdlib_registry

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LIBRARY_RULES_PATH = REPO_ROOT / "adapter_catalogs" / "library_rules.json"

FROZEN_LANGUAGES: tuple[str, ...] = tuple(stdlib_registry.LANGUAGES)
_ADAPTER_CATALOG_LANGUAGES = frozenset({"python", "c", "cpp", "java", "rust", "csharp"})

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_POS_INDEX_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_SIMPLE_VALUE_RE = re.compile(
    r"""^(?:[A-Za-z_]\w*|[+-]?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?)(?:[uUlLfF]+)?|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')$"""
)
_VALID_FORMS = frozenset({"expression", "statement", "review"})
_VALID_EFFECTS = frozenset(
    {"pure", "read", "write", "io", "time", "random", "alloc", "memory", "review", "unknown"}
)


class AdapterValidationError(ValueError):
    """Raised when a user-supplied adapter JSON rule file fails schema or placeholder validation."""


def normalize_language(language: str) -> str:
    """Normalize a language name or common alias (e.g. ``ts`` -> ``typescript``)."""
    if not isinstance(language, str) or not language.strip():
        raise ValueError(f"unsupported language: {language!r}")
    norm = languages.normalize_language(language)
    if norm not in languages.LANGUAGES:
        raise ValueError(f"unsupported language: {language!r}")
    return norm


def _parse_template_placeholders(
    template: str,
    *,
    explicit_parameters: Sequence[str] | None = None,
    expected_arity: int | None = None,
    rule_label: str = "rule",
) -> tuple[tuple[str, ...], bool, tuple[str, ...]]:
    """Validate format placeholders and return ``(parameters, is_positional, repeated_fields)``."""
    if not isinstance(template, str) or not template.strip() or "\x00" in template:
        raise AdapterValidationError(f"{rule_label}: target_template must be a nonempty string without NUL bytes")
    try:
        parsed = list(Formatter().parse(template))
    except ValueError as exc:
        raise AdapterValidationError(f"{rule_label}: invalid target_template format syntax: {exc}") from exc

    raw_fields: list[str] = []
    for _literal, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if conversion is not None or format_spec:
            raise AdapterValidationError(
                f"{rule_label}: format conversions and specs are not allowed in placeholder {{{field_name}}}"
            )
        if not field_name or "." in field_name or "[" in field_name or "]" in field_name:
            raise AdapterValidationError(
                f"{rule_label}: invalid placeholder {field_name!r} in target_template"
            )
        raw_fields.append(field_name)

    positional_flags = [bool(_POS_INDEX_RE.fullmatch(f)) for f in raw_fields]
    if any(positional_flags) and not all(positional_flags):
        raise AdapterValidationError(
            f"{rule_label}: target_template cannot mix positional and named placeholders"
        )

    is_positional = bool(raw_fields) and all(positional_flags)
    if is_positional:
        if explicit_parameters is not None:
            raise AdapterValidationError(
                f"{rule_label}: positional placeholders cannot be combined with explicit parameters"
            )
        indices = sorted({int(f) for f in raw_fields})
        if indices != list(range(len(indices))):
            raise AdapterValidationError(
                f"{rule_label}: positional placeholders must be contiguous starting at 0, got {indices}"
            )
        params = tuple(str(i) for i in indices)
        repeated = tuple(sorted({f for f in raw_fields if raw_fields.count(f) > 1}, key=int))
    else:
        for field in raw_fields:
            if not _IDENT_RE.fullmatch(field):
                raise AdapterValidationError(
                    f"{rule_label}: placeholder {field!r} must be a valid identifier"
                )
        seen_order: list[str] = []
        for field in raw_fields:
            if field not in seen_order:
                seen_order.append(field)
        if explicit_parameters is not None:
            if not isinstance(explicit_parameters, (list, tuple)) or any(
                not isinstance(p, str) or not _IDENT_RE.fullmatch(p) for p in explicit_parameters
            ):
                raise AdapterValidationError(
                    f"{rule_label}: parameters must be a list of valid identifier strings"
                )
            if len(explicit_parameters) != len(set(explicit_parameters)):
                raise AdapterValidationError(f"{rule_label}: duplicate parameter names in parameters")
            if set(explicit_parameters) != set(seen_order):
                raise AdapterValidationError(
                    f"{rule_label}: template placeholders {sorted(seen_order)} do not match "
                    f"declared parameters {sorted(explicit_parameters)}"
                )
            params = tuple(explicit_parameters)
        else:
            params = tuple(seen_order)
        repeated = tuple(sorted({f for f in raw_fields if raw_fields.count(f) > 1}))

    if expected_arity is not None and len(params) != expected_arity:
        raise AdapterValidationError(
            f"{rule_label}: template placeholder count ({len(params)}) does not match arity ({expected_arity})"
        )
    return params, is_positional, repeated


@dataclass(frozen=True, slots=True)
class AdapterRule:
    """One validated user-override or built-in library rule."""

    rule_id: str
    kind: str  # "override" | "library_rule"
    source_languages: tuple[str, ...]
    target_languages: tuple[str, ...]  # empty tuple => applies to any target language
    source_symbol: str
    op_id: str
    parameters: tuple[str, ...]
    positional: bool
    arity: int | None
    target_template: str | None
    imports: tuple[str, ...]
    effect: str
    form: str
    returns: str
    contract: tuple[str, ...]
    repeated_parameters: tuple[str, ...] = ()
    abis: tuple[str, ...] = ()
    operation: str | None = None
    review_required: bool = False

    def matches(self, source_lang: str, target_lang: str, symbol: str, *, arity: int | None = None) -> bool:
        if source_lang not in self.source_languages:
            return False
        if self.target_languages and target_lang not in self.target_languages:
            return False
        if symbol != self.source_symbol and symbol != self.op_id:
            return False
        if arity is not None and self.arity is not None and self.arity != arity:
            return False
        return True

    def to_lookup_dict(self, source_lang: str, target_lang: str, source_tag: str) -> dict[str, object]:
        return {
            "op_id": self.op_id,
            "source_language": source_lang,
            "target_language": target_lang,
            "source_symbol": self.source_symbol,
            "category": self.op_id.split(".", 1)[0] if "." in self.op_id else "adapter",
            "parameters": list(self.parameters),
            "positional": self.positional,
            "returns": self.returns,
            "template": self.target_template,
            "imports": list(self.imports),
            "effect": self.effect,
            "form": self.form,
            "contract": list(self.contract),
            "source": source_tag,
            "ambiguous": False,
            "alternatives": [self.op_id],
            "rule_id": self.rule_id,
            "review_required": self.review_required,
            "operation": self.operation,
            "abis": list(self.abis),
        }


def _validate_str_list(value: object, *, field: str, rule_label: str, allow_empty_items: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise AdapterValidationError(f"{rule_label}: {field} must be a list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or (not allow_empty_items and not item.strip()):
            raise AdapterValidationError(f"{rule_label}: {field} entries must be nonempty strings")
        out.append(item)
    return tuple(out)


def _parse_single_rule(raw: object, index: int) -> AdapterRule:
    label = f"rules[{index}]"
    if not isinstance(raw, Mapping):
        raise AdapterValidationError(f"{label}: rule entry must be a JSON object")

    is_override_shape = "source_symbol" in raw or "target_template" in raw or "source_lang" in raw
    is_library_shape = "symbol" in raw and "languages" in raw

    if not is_override_shape and not is_library_shape:
        raise AdapterValidationError(
            f"{label}: expected either simple override fields "
            "(source_lang, target_lang, source_symbol, target_template) "
            "or library_rules.json fields (symbol, languages, operation)"
        )

    explicit_id = raw.get("id")
    if explicit_id is not None and (not isinstance(explicit_id, str) or not explicit_id.strip()):
        raise AdapterValidationError(f"{label}: id must be a nonempty string")

    if is_override_shape and not is_library_shape:
        for req in ("source_lang", "target_lang", "source_symbol", "target_template"):
            if req not in raw:
                raise AdapterValidationError(f"{label}: missing required field {req!r}")
        try:
            src_lang = normalize_language(raw["source_lang"])
            dst_lang = normalize_language(raw["target_lang"])
        except ValueError as exc:
            raise AdapterValidationError(f"{label}: {exc}") from exc

        symbol = raw["source_symbol"]
        if not isinstance(symbol, str) or not symbol.strip():
            raise AdapterValidationError(f"{label}: source_symbol must be a nonempty string")

        explicit_params = raw.get("parameters")
        arity_raw = raw.get("arity")
        if arity_raw is not None and (isinstance(arity_raw, bool) or not isinstance(arity_raw, int) or arity_raw < 0):
            raise AdapterValidationError(f"{label}: arity must be a nonnegative integer")

        params, positional, repeated = _parse_template_placeholders(
            raw["target_template"],
            explicit_parameters=explicit_params,
            expected_arity=arity_raw,
            rule_label=label,
        )

        imports = _validate_str_list(raw.get("imports", []), field="imports", rule_label=label)
        effect = raw.get("effect", "pure")
        if not isinstance(effect, str) or effect not in _VALID_EFFECTS:
            raise AdapterValidationError(f"{label}: invalid effect {effect!r}")
        form = raw.get("form", "expression")
        if not isinstance(form, str) or form not in _VALID_FORMS:
            raise AdapterValidationError(f"{label}: invalid form {form!r}")
        returns = raw.get("returns", "any")
        if not isinstance(returns, str) or not returns.strip():
            raise AdapterValidationError(f"{label}: returns must be a nonempty string")

        contract_raw = raw.get("contract", ["user_adapter_override"])
        contract = _validate_str_list(contract_raw, field="contract", rule_label=label)
        op_id = raw.get("op_id")
        if op_id is not None and (not isinstance(op_id, str) or not op_id.strip()):
            raise AdapterValidationError(f"{label}: op_id must be a nonempty string")
        resolved_op_id = op_id or f"adapter.{symbol}"
        rule_id = explicit_id or f"override.{index}.{src_lang}_to_{dst_lang}.{symbol}"

        return AdapterRule(
            rule_id=rule_id,
            kind="override",
            source_languages=(src_lang,),
            target_languages=(dst_lang,),
            source_symbol=symbol,
            op_id=resolved_op_id,
            parameters=params,
            positional=positional,
            arity=len(params),
            target_template=raw["target_template"],
            imports=imports,
            effect=effect,
            form=form,
            returns=returns,
            contract=contract,
            repeated_parameters=repeated,
        )

    # library_rules.json shape (optionally extended with target_lang / target_template / imports)
    symbol = raw.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        raise AdapterValidationError(f"{label}: symbol must be a nonempty string")

    langs_raw = raw.get("languages")
    if not isinstance(langs_raw, list) or not langs_raw:
        raise AdapterValidationError(f"{label}: languages must be a nonempty list")
    src_langs: list[str] = []
    for lang in langs_raw:
        try:
            src_langs.append(normalize_language(lang))
        except ValueError as exc:
            raise AdapterValidationError(f"{label}: {exc}") from exc

    operation = raw.get("operation")
    if not isinstance(operation, str) or not operation.strip():
        raise AdapterValidationError(f"{label}: operation must be a nonempty string")

    arity_raw = raw.get("arity")
    if arity_raw is not None and (isinstance(arity_raw, bool) or not isinstance(arity_raw, int) or arity_raw < 0):
        raise AdapterValidationError(f"{label}: arity must be a nonnegative integer or null")

    abis = _validate_str_list(raw.get("abis", []), field="abis", rule_label=label)
    effects = _validate_str_list(raw.get("effects", []), field="effects", rule_label=label)
    condition = raw.get("condition", "")
    if not isinstance(condition, str):
        raise AdapterValidationError(f"{label}: condition must be a string")

    target_langs: tuple[str, ...] = ()
    if "target_lang" in raw and raw["target_lang"] is not None:
        try:
            target_langs = (normalize_language(raw["target_lang"]),)
        except ValueError as exc:
            raise AdapterValidationError(f"{label}: {exc}") from exc
    elif "target_languages" in raw and raw["target_languages"] is not None:
        raw_targets = raw["target_languages"]
        if not isinstance(raw_targets, list) or not raw_targets:
            raise AdapterValidationError(f"{label}: target_languages must be a nonempty list")
        try:
            target_langs = tuple(normalize_language(t) for t in raw_targets)
        except ValueError as exc:
            raise AdapterValidationError(f"{label}: {exc}") from exc

    imports = _validate_str_list(raw.get("imports", []), field="imports", rule_label=label)
    review_required = operation == "review"
    template: str | None = raw.get("target_template")
    params: tuple[str, ...] = ()
    positional = False
    repeated: tuple[str, ...] = ()
    if template is not None:
        params, positional, repeated = _parse_template_placeholders(
            template,
            explicit_parameters=raw.get("parameters"),
            expected_arity=arity_raw,
            rule_label=label,
        )
    elif operation == "identity_hint" and arity_raw is not None and arity_raw >= 1:
        params = tuple(f"arg{i}" for i in range(arity_raw))
        template = "({arg0})"
    elif arity_raw is not None:
        params = tuple(f"arg{i}" for i in range(arity_raw))

    effect_summary = "review" if review_required else (effects[0] if len(effects) == 1 and effects[0] in _VALID_EFFECTS else ("pure" if not effects else "io" if "io" in effects else "write"))
    form = "review" if review_required else str(raw.get("form", "expression"))
    if form not in _VALID_FORMS:
        raise AdapterValidationError(f"{label}: invalid form {form!r}")

    contract = (condition,) if condition else (f"library_rule:{operation}",)
    op_id = raw.get("op_id") or f"library_rule.{symbol}"
    rule_id = explicit_id or f"library_rule.{index}.{symbol}"

    return AdapterRule(
        rule_id=rule_id,
        kind="library_rule",
        source_languages=tuple(dict.fromkeys(src_langs)),
        target_languages=target_langs,
        source_symbol=symbol,
        op_id=op_id,
        parameters=params,
        positional=positional,
        arity=arity_raw if arity_raw is not None else (len(params) if template is not None else None),
        target_template=template,
        imports=imports,
        effect=effect_summary,
        form=form,
        returns=str(raw.get("returns", "any")),
        contract=contract,
        repeated_parameters=repeated,
        abis=abis,
        operation=operation,
        review_required=review_required,
    )


class AdapterRuleSet:
    """Validated collection of user adapter overrides and/or ``library_rules.json`` rules."""

    def __init__(
        self,
        rules: Sequence[AdapterRule],
        *,
        schema: int = 1,
        source_path: Path | None = None,
        sha256: str | None = None,
    ) -> None:
        seen_ids: set[str] = set()
        for rule in rules:
            if rule.rule_id in seen_ids:
                raise AdapterValidationError(f"duplicate adapter rule id: {rule.rule_id!r}")
            seen_ids.add(rule.rule_id)
        self.schema = schema
        self.rules: tuple[AdapterRule, ...] = tuple(rules)
        self.source_path = source_path
        if sha256 is None:
            canonical = json.dumps(
                {
                    "schema": schema,
                    "rules": [
                        {
                            "rule_id": r.rule_id,
                            "source_languages": list(r.source_languages),
                            "target_languages": list(r.target_languages),
                            "source_symbol": r.source_symbol,
                            "op_id": r.op_id,
                            "target_template": r.target_template,
                            "imports": list(r.imports),
                            "operation": r.operation,
                        }
                        for r in self.rules
                    ],
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            sha256 = hashlib.sha256(canonical).hexdigest()
        self.sha256 = sha256

    @property
    def rule_ids(self) -> list[str]:
        return [rule.rule_id for rule in self.rules]

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        source_path: Path | None = None,
        sha256: str | None = None,
    ) -> AdapterRuleSet:
        if not isinstance(data, Mapping):
            raise AdapterValidationError("adapter rules document must be a JSON object")
        schema = data.get("schema", 1)
        if isinstance(schema, bool) or not isinstance(schema, int) or schema < 1:
            raise AdapterValidationError(f"invalid adapter schema version: {schema!r}")
        raw_rules = data.get("rules")
        if not isinstance(raw_rules, list):
            raise AdapterValidationError("adapter rules document must contain a 'rules' list")
        parsed = [_parse_single_rule(item, idx) for idx, item in enumerate(raw_rules)]
        return cls(parsed, schema=schema, source_path=source_path, sha256=sha256)

    @classmethod
    def from_file(cls, path: str | Path) -> AdapterRuleSet:
        resolved = Path(path).resolve()
        if not resolved.is_file():
            raise AdapterValidationError(f"adapter rules file not found: {resolved}")
        raw_bytes = resolved.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        try:
            data = json.loads(raw_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AdapterValidationError(f"failed to parse adapter JSON {resolved}: {exc}") from exc
        return cls.from_dict(data, source_path=resolved, sha256=digest)

    @classmethod
    @lru_cache(maxsize=1)
    def default_library_rules(cls) -> AdapterRuleSet:
        if not DEFAULT_LIBRARY_RULES_PATH.is_file():
            return cls(())
        return cls.from_file(DEFAULT_LIBRARY_RULES_PATH)

    def rules_for_pair(self, source_lang: str, target_lang: str) -> list[AdapterRule]:
        src = normalize_language(source_lang)
        dst = normalize_language(target_lang)
        return [
            rule
            for rule in self.rules
            if src in rule.source_languages and (not rule.target_languages or dst in rule.target_languages)
        ]

    def lookup_override(
        self,
        source_lang: str,
        target_lang: str,
        symbol: str,
        *,
        arity: int | None = None,
        source_tag: str = "user_adapter",
    ) -> dict[str, object] | None:
        """Look up a matching rule strictly inside this rule set (no stdlib fallback)."""
        src = normalize_language(source_lang)
        dst = normalize_language(target_lang)
        # Prefer explicit override rules over generic library_rule entries.
        matches = [r for r in self.rules if r.matches(src, dst, symbol, arity=arity)]
        if not matches:
            return None
        matches.sort(key=lambda r: (0 if r.kind == "override" else 1, 0 if r.target_languages else 1))
        chosen = matches[0]
        if chosen.kind == "library_rule" and chosen.target_template is None and not chosen.review_required:
            base = _lookup_stdlib_registry_only(src, dst, symbol, arity=arity)
            if base is not None:
                merged = dict(base)
                merged["source"] = source_tag
                merged["rule_id"] = chosen.rule_id
                merged["library_rule"] = {
                    "rule_id": chosen.rule_id,
                    "operation": chosen.operation,
                    "abis": list(chosen.abis),
                    "arity": chosen.arity,
                    "condition": chosen.contract[0] if chosen.contract else "",
                }
                merged["contract"] = list(dict.fromkeys([*chosen.contract, *base["contract"]]))
                return merged
        return chosen.to_lookup_dict(src, dst, source_tag)

    def lookup(
        self,
        source_lang: str,
        target_lang: str,
        symbol: str,
        *,
        arity: int | None = None,
    ) -> dict[str, object] | None:
        """Resolve ``symbol`` via user overrides first, then fall back to ``stdlib_registry``."""
        return lookup_stdlib_op(source_lang, target_lang, symbol, arity=arity, adapters=self)

    def render(
        self,
        source_lang: str,
        target_lang: str,
        symbol: str,
        args: Sequence[str] | Mapping[str, str],
    ) -> dict[str, object] | None:
        """Render a call using user overrides first, then falling back to ``stdlib_registry``."""
        return render_stdlib_call(source_lang, target_lang, symbol, args, adapters=self)

    def metadata(self, source_lang: str | None = None, target_lang: str | None = None) -> dict[str, object]:
        meta: dict[str, object] = {
            "path": str(self.source_path) if self.source_path is not None else None,
            "sha256": self.sha256,
            "schema": self.schema,
            "rule_count": len(self.rules),
            "rule_ids": self.rule_ids,
        }
        if source_lang is not None and target_lang is not None:
            meta["applicable_rule_ids"] = [r.rule_id for r in self.rules_for_pair(source_lang, target_lang)]
        return meta


_LIBRARY_RULE_STDLIB_ALIASES: dict[str, str] = {
    "__builtin_abs": "math.int.abs",
    "__builtin_labs": "math.int.abs",
    "__builtin_llabs": "math.int.abs",
    "__builtin_popcount": "bitwise.popcount",
}


def library_rules_for_symbol(source_lang: str, symbol: str) -> list[dict[str, object]]:
    """Return matching entries from ``adapter_catalogs/library_rules.json`` for ``(source_lang, symbol)``."""
    src = normalize_language(source_lang)
    default_set = AdapterRuleSet.default_library_rules()
    out: list[dict[str, object]] = []
    for rule in default_set.rules:
        if src in rule.source_languages and rule.source_symbol == symbol:
            out.append({
                "rule_id": rule.rule_id,
                "symbol": rule.source_symbol,
                "languages": list(rule.source_languages),
                "abis": list(rule.abis),
                "arity": rule.arity,
                "operation": rule.operation,
                "review_required": rule.review_required,
                "contract": list(rule.contract),
            })
    return out


def _entry_from_stdlib_op(
    op: stdlib_registry.StdlibOp,
    src: str,
    dst: str,
    symbol: str,
    *,
    alternatives: Sequence[str],
    library_rule: Mapping[str, object] | None = None,
) -> dict[str, object]:
    spec = op.langs[dst]
    contract = list(spec.requirements)
    if library_rule and library_rule.get("contract"):
        for item in library_rule["contract"]:
            if item not in contract:
                contract.append(str(item))
    return {
        "op_id": op.op_id,
        "source_language": src,
        "target_language": dst,
        "source_symbol": symbol,
        "category": op.category,
        "parameters": list(op.parameters),
        "positional": False,
        "returns": op.returns,
        "template": spec.template,
        "imports": list(spec.imports),
        "effect": spec.effect,
        "form": spec.form,
        "contract": contract,
        "source": "stdlib_registry",
        "ambiguous": len(alternatives) > 1,
        "alternatives": list(alternatives),
        "rule_id": None,
        "review_required": bool(library_rule and library_rule.get("review_required")),
        "library_rule": dict(library_rule) if library_rule is not None else None,
    }


def _lookup_stdlib_registry_only(
    src: str,
    dst: str,
    symbol: str,
    *,
    arity: int | None = None,
) -> dict[str, object] | None:
    lib_rules = library_rules_for_symbol(src, symbol)
    lib_rule = next((r for r in lib_rules if r["review_required"]), lib_rules[0] if lib_rules else None)

    direct = stdlib_registry.lookup_operation(symbol)
    if direct is not None:
        if arity is not None and len(direct.parameters) != arity:
            return None
        return _entry_from_stdlib_op(direct, src, dst, symbol, alternatives=[direct.op_id], library_rule=lib_rule)

    matches = list(stdlib_registry.resolve_symbol(src, symbol))
    if not matches and symbol in _LIBRARY_RULE_STDLIB_ALIASES:
        alias_op = stdlib_registry.lookup_operation(_LIBRARY_RULE_STDLIB_ALIASES[symbol])
        if alias_op is not None:
            matches = [alias_op.op_id]
    if arity is not None and matches:
        matches = [op_id for op_id in matches if len(stdlib_registry.REGISTRY[op_id].parameters) == arity]
    if not matches:
        return None
    chosen = stdlib_registry.REGISTRY[matches[0]]
    return _entry_from_stdlib_op(chosen, src, dst, symbol, alternatives=matches, library_rule=lib_rule)


def _lookup_adapter_catalog_only(
    src: str,
    dst: str,
    symbol: str,
    *,
    arity: int | None = None,
) -> dict[str, object] | None:
    if src not in _ADAPTER_CATALOG_LANGUAGES or dst not in _ADAPTER_CATALOG_LANGUAGES:
        return None
    src_adapter = adapter_runtime.get_adapter(src)
    dst_adapter = adapter_runtime.get_adapter(dst)

    candidates: list[dict[str, Any]] = []
    if symbol in src_adapter.OPERATIONS:
        candidates.append({"id": symbol, **src_adapter.OPERATIONS[symbol]})
    else:
        candidates.extend(src_adapter.lookup_symbol(symbol))

    viable: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for cand in candidates:
        op_id = cand["id"]
        target_op = dst_adapter.OPERATIONS.get(op_id)
        if target_op is None:
            continue
        if cand.get("type_parameters") or target_op.get("type_parameters"):
            continue
        if arity is not None and len(target_op["parameters"]) != arity:
            continue
        viable.append((op_id, cand, target_op))

    if not viable:
        return None
    op_id, src_op, dst_op = viable[0]
    lib_rules = library_rules_for_symbol(src, symbol)
    lib_rule = lib_rules[0] if lib_rules else None
    review_required = bool(lib_rule and lib_rule.get("review_required"))
    contract = list(dict.fromkeys([
        *src_op.get("requirements", ()),
        *dst_op.get("requirements", ()),
        *(lib_rule.get("contract", ()) if lib_rule else ()),
    ]))
    return {
        "op_id": op_id,
        "source_language": src,
        "target_language": dst,
        "source_symbol": symbol,
        "category": op_id.split(".", 1)[0] if "." in op_id else "adapter",
        "parameters": list(dst_op["parameters"]),
        "positional": False,
        "returns": dst_op["returns"],
        "template": None if review_required else dst_op["template"],
        "imports": list(dst_op["imports"]),
        "effect": dst_op["effect"],
        "form": "review" if review_required else dst_op["form"],
        "contract": contract,
        "source": "adapter_catalog",
        "ambiguous": len(viable) > 1,
        "alternatives": [item[0] for item in viable],
        "rule_id": lib_rule["rule_id"] if lib_rule else None,
        "review_required": review_required,
        "library_rule": dict(lib_rule) if lib_rule is not None else None,
    }


def lookup_stdlib_op(
    source_lang: str,
    target_lang: str,
    symbol: str,
    *,
    arity: int | None = None,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object] | None:
    """Resolve a source stdlib symbol or canonical op ID to its target template and metadata.

    Resolution order:
    1. User-supplied ``adapters`` (if provided)
    2. ``universal_migrator.stdlib_registry`` (166 ops across 8x8 languages)
    3. ``adapter_catalogs.runtime`` (6 core languages)
    4. Built-in ``adapter_catalogs/library_rules.json`` (including review-required C/C++ builtins)
    """
    if not isinstance(symbol, str) or not symbol.strip():
        return None
    src = normalize_language(source_lang)
    dst = normalize_language(target_lang)
    sym = symbol.strip()

    if adapters is not None:
        hit = adapters.lookup_override(src, dst, sym, arity=arity, source_tag="user_adapter")
        if hit is not None:
            return hit

    hit = _lookup_stdlib_registry_only(src, dst, sym, arity=arity)
    if hit is not None:
        return hit

    hit = _lookup_adapter_catalog_only(src, dst, sym, arity=arity)
    if hit is not None:
        return hit

    default_rules = AdapterRuleSet.default_library_rules()
    return default_rules.lookup_override(src, dst, sym, arity=arity, source_tag="library_rules")


def _render_safe(template: str, bindings: Mapping[str, str], *, positional: bool) -> tuple[str, list[str]]:
    for key, val in bindings.items():
        if not isinstance(val, str) or not val.strip() or "\x00" in val:
            raise ValueError(f"argument {key!r} must be a nonempty string without NUL bytes")
    if positional:
        names = [field for _, field, _, _ in Formatter().parse(template) if field is not None]
        repeated = sorted({k for k in names if names.count(k) > 1}, key=int)
        for field in repeated:
            if not _SIMPLE_VALUE_RE.fullmatch(bindings[field].strip()):
                raise ValueError(f"bind positional arg {field} to a temporary before repeated evaluation")
        ordered = [bindings[str(i)] for i in range(len(bindings))]
        return template.format(*ordered), repeated

    repeated_list = list(stdlib_registry.repeated_fields(template))
    for field in repeated_list:
        if not _SIMPLE_VALUE_RE.fullmatch(bindings[field].strip()):
            raise ValueError(f"bind {field} to a temporary before repeated evaluation")
    return template.format(**bindings), repeated_list


def render_stdlib_call(
    source_lang: str,
    target_lang: str,
    symbol: str,
    args: Sequence[str] | Mapping[str, str],
    *,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object] | None:
    """Render a target-language call for ``symbol`` with safe argument substitution + imports."""
    if isinstance(args, (str, bytes)):
        raise ValueError("args must be a sequence of argument expressions or a parameter mapping, not str/bytes")

    arity = len(args)
    entry = lookup_stdlib_op(source_lang, target_lang, symbol, arity=arity, adapters=adapters)
    if entry is None:
        # Retry without arity constraint so we can give an explicit arity error for known symbols.
        entry = lookup_stdlib_op(source_lang, target_lang, symbol, adapters=adapters)
        if entry is None:
            return None

    if entry.get("review_required"):
        return None

    template = entry.get("template")
    if not isinstance(template, str) or not template:
        return None

    params = list(entry["parameters"])
    positional = bool(entry.get("positional", False))

    if isinstance(args, Mapping):
        if positional:
            raise ValueError(f"{entry['op_id']}: positional adapter template requires sequence args, not mapping")
        if set(args.keys()) != set(params):
            raise ValueError(f"{entry['op_id']}: expected arguments {params}, got {sorted(args.keys())}")
        bindings = {k: str(args[k]) for k in params}
    else:
        arg_list = list(args)
        if len(arg_list) != len(params):
            raise ValueError(f"{entry['op_id']}: expected {len(params)} arguments ({params}), got {len(arg_list)}")
        if any(not isinstance(a, str) for a in arg_list):
            raise ValueError(f"{entry['op_id']}: all arguments must be strings")
        bindings = dict(zip(params, arg_list, strict=True))

    rendered, repeated = _render_safe(template, bindings, positional=positional)
    return {
        "op_id": entry["op_id"],
        "source_language": entry["source_language"],
        "target_language": entry["target_language"],
        "source_symbol": symbol,
        "code": rendered,
        "target_expression": rendered,
        "imports": list(entry["imports"]),
        "effect": entry["effect"],
        "form": entry["form"],
        "contract": list(entry["contract"]),
        "returns": entry["returns"],
        "repeated_parameters": repeated,
        "source": entry["source"],
        "rule_id": entry.get("rule_id"),
    }


def bridge_summary(
    source_lang: str,
    target_lang: str,
    *,
    adapters: AdapterRuleSet | None = None,
) -> dict[str, object]:
    """Summarize available stdlib operations and adapter rules for ``source_lang -> target_lang``."""
    src = normalize_language(source_lang)
    dst = normalize_language(target_lang)

    categories: dict[str, int] = {}
    source_symbols: set[str] = set()
    target_imports: set[str] = set()
    for op in stdlib_registry.REGISTRY.values():
        categories[op.category] = categories.get(op.category, 0) + 1
        source_symbols.update(op.langs[src].symbols)
        target_imports.update(op.langs[dst].imports)

    catalog_available = src in _ADAPTER_CATALOG_LANGUAGES and dst in _ADAPTER_CATALOG_LANGUAGES
    catalog_shared_ops = 0
    if catalog_available:
        src_ops = adapter_runtime.get_adapter(src).OPERATIONS
        dst_ops = adapter_runtime.get_adapter(dst).OPERATIONS
        catalog_shared_ops = len(src_ops.keys() & dst_ops.keys())

    builtin_rules = AdapterRuleSet.default_library_rules().rules_for_pair(src, dst)
    user_rules = adapters.rules_for_pair(src, dst) if adapters is not None else []

    return {
        "source_language": src,
        "target_language": dst,
        "stdlib_operations": len(stdlib_registry.REGISTRY),
        "stdlib_categories": dict(sorted(categories.items())),
        "source_symbols_indexed": len(source_symbols),
        "target_imports_catalog": sorted(target_imports),
        "adapter_catalog_available": catalog_available,
        "adapter_catalog_shared_operations": catalog_shared_ops,
        "builtin_library_rules": len(builtin_rules),
        "builtin_library_rule_symbols": [r.source_symbol for r in builtin_rules],
        "user_adapter_rules": len(user_rules),
        "user_adapter_rule_ids": [r.rule_id for r in user_rules],
        "user_adapters_sha256": adapters.sha256 if adapters is not None else None,
    }


PACKS_DIR = Path(__file__).resolve().parents[2] / "adapter_catalogs" / "packs"


def list_adapter_packs() -> tuple[str, ...]:
    """Return sorted names of built-in ecosystem adapter packs."""
    if not PACKS_DIR.is_dir():
        return ()
    return tuple(sorted(p.stem for p in PACKS_DIR.glob("*.json") if p.is_file()))


def load_adapter_pack(name: str) -> AdapterRuleSet:
    """Load and validate a built-in ecosystem adapter pack by name."""
    clean = name.strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        raise AdapterValidationError(f"invalid adapter pack name: {name!r}")
    path = PACKS_DIR / f"{clean}.json"
    if not path.is_file():
        available = ", ".join(list_adapter_packs()) or "(none)"
        raise AdapterValidationError(f"unknown adapter pack {name!r}; available packs: {available}")
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list):
        raise AdapterValidationError(f"adapter pack {name!r}: 'rules' must be a list")
    rules = [_parse_single_rule(entry, idx) for idx, entry in enumerate(raw_rules)]
    return AdapterRuleSet(rules, schema=1, source_path=path)


def merge_adapter_rules(
    adapters: str | Path | AdapterRuleSet | None = None,
    adapter_packs: Sequence[str] = (),
) -> AdapterRuleSet:
    """Merge built-in adapter packs with the user's own rules, which win over a pack's rule of the same id."""
    merged: list[AdapterRule] = []
    seen_ids: set[str] = set()
    for pack_name in adapter_packs:
        pack = load_adapter_pack(pack_name)
        for rule in pack.rules:
            if rule.rule_id not in seen_ids:
                seen_ids.add(rule.rule_id)
                merged.append(rule)
    source_path: Path | None = None
    if adapters is not None:
        user_set = adapters if isinstance(adapters, AdapterRuleSet) else AdapterRuleSet.from_file(adapters)
        source_path = user_set.source_path if isinstance(adapters, AdapterRuleSet) else Path(adapters)
        for rule in user_set.rules:
            if rule.rule_id in seen_ids:
                merged = [r for r in merged if r.rule_id != rule.rule_id]
            seen_ids.add(rule.rule_id)
            merged.append(rule)
    return AdapterRuleSet(merged, schema=1, source_path=source_path)


__all__ = [
    "AdapterRule",
    "AdapterRuleSet",
    "AdapterValidationError",
    "DEFAULT_LIBRARY_RULES_PATH",
    "FROZEN_LANGUAGES",
    "PACKS_DIR",
    "bridge_summary",
    "library_rules_for_symbol",
    "list_adapter_packs",
    "load_adapter_pack",
    "lookup_stdlib_op",
    "merge_adapter_rules",
    "normalize_language",
    "render_stdlib_call",
]
