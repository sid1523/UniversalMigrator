"""Per-node disposition ledger for UIR frontends and pipeline enforcement."""
from __future__ import annotations

from collections import Counter
from typing import Any

DISPOSITION_STATUSES = frozenset(("lowered", "retained", "rejected", "approximated"))


def make_entry(status: str, kind: str, location: str, detail: str = "") -> dict[str, str]:
    """Build and validate a canonical disposition record."""
    if status not in DISPOSITION_STATUSES:
        raise ValueError(f"invalid disposition status: {status!r}")
    return {
        "status": status,
        "kind": str(kind),
        "location": str(location),
        "detail": str(detail),
    }


class DispositionLedger:
    """Collects lowered, retained, rejected, and approximated node dispositions."""

    def __init__(self) -> None:
        self._entries: list[dict[str, str]] = []

    def record(self, status: str, kind: str, location: str, detail: str = "") -> dict[str, str]:
        entry = make_entry(status, kind, location, detail)
        self._entries.append(entry)
        return entry

    def summary(self) -> dict[str, int]:
        counts = Counter(e["status"] for e in self._entries)
        return {status: int(counts.get(status, 0)) for status in ("lowered", "retained", "rejected", "approximated")}

    def non_lowered(self) -> list[dict[str, str]]:
        return [e for e in self._entries if e["status"] != "lowered"]

    def to_list(self) -> list[dict[str, str]]:
        return list(self._entries)


def summarize_dispositions(entries: list[dict[str, str]]) -> dict[str, int]:
    """Return fixed-key counts for all four disposition statuses."""
    counts = Counter(e.get("status", "") for e in entries)
    return {status: int(counts.get(status, 0)) for status in ("lowered", "retained", "rejected", "approximated")}


def enforce_dispositions(entries: list[dict[str, str]], *, allow_partial: bool = False) -> None:
    """Reject any module containing rejected (or, by default, approximated) nodes."""
    blocked = ("rejected",) if allow_partial else ("rejected", "approximated")
    for entry in entries:
        status = entry.get("status")
        if status in blocked:
            loc = entry.get("location", "<unknown>")
            kind = entry.get("kind", "node")
            detail = entry.get("detail", "")
            suffix = f": {detail}" if detail else ""
            raise ValueError(f"{loc}: {status} {kind}{suffix}")


def record_module_dispositions(mod: Any, source_lang: str, *, overwrite: bool = False) -> list[dict[str, str]]:
    """Populate lowered entries for every top-level declaration and main statement in a UIRModule."""
    existing = list(getattr(mod, "dispositions", ()))
    if existing and not overwrite and any(e.get("status") == "lowered" for e in existing):
        return existing
    loc = f"{mod.name} ({source_lang})"
    out: list[dict[str, str]] = []
    for c in mod.constants:
        out.append(make_entry("lowered", "constant", f"{loc}:{c.name}", c.name))
    for en in mod.enums:
        out.append(make_entry("lowered", "enum", f"{loc}:{en.name}", en.name))
    for st in mod.structs:
        out.append(make_entry("lowered", "struct", f"{loc}:{st.name}", st.name))
        for m in st.methods:
            out.append(make_entry("lowered", "method", f"{loc}:{st.name}.{m.name}", f"{st.name}.{m.name}"))
        for m in st.static_methods:
            out.append(make_entry("lowered", "static_method", f"{loc}:{st.name}.{m.name}", f"{st.name}.{m.name}"))
    for fn in mod.functions:
        out.append(make_entry("lowered", "function", f"{loc}:{fn.name}", fn.name))
    for i, stmt in enumerate(mod.main_body):
        out.append(make_entry("lowered", f"main:{type(stmt).__name__}", f"{loc}:main[{i}]", ""))
    # Preserve any frontend-recorded retained/rejected/approximated entries.
    for entry in existing:
        if entry.get("status") != "lowered":
            out.append(entry)
    mod.dispositions = out
    return out
